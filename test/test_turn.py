"""Side-to-move must agree with the board, even right after a move.

chess.com repaints the board first and catches the move list and its own
``[fen]`` up a beat later. A read taken in that window used to pair the new
placement with the *previous* side to move, so the turn field came back
stuck on ``w`` -- and a bot playing Black would then think it is White's
turn forever.

These tests drive the adapter with a scripted page, so no browser is needed.
"""

from __future__ import annotations

import asyncio
import copy
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chess

from pawnstorm.board.chesscom import ChesscomAdapter

START_PLACEMENT = chess.STARTING_FEN.split(" ")[0]
E4_PLACEMENT = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR"


def make_state(placement: str, plies: int, exposed: Optional[str]) -> dict:
    """Build a ``_READ_JS``-shaped state for a placement string."""
    board = chess.Board.empty()
    board.set_board_fen(placement)
    pieces = []
    for square, piece in board.piece_map().items():
        file_digit = chess.square_file(square) + 1
        rank_digit = chess.square_rank(square) + 1
        colour = "w" if piece.color == chess.WHITE else "b"
        pieces.append(
            f"piece {colour}{piece.symbol()} square-{file_digit}{rank_digit}"
        )
    return {"pieces": pieces, "exposedFen": exposed, "plies": plies}


class ScriptedPage:
    """A page that hands out a fixed script of states, then repeats the last."""

    def __init__(self, states: List[dict]) -> None:
        self.states = list(states)
        self.calls = 0

    async def evaluate(self, expression):
        state = copy.deepcopy(
            self.states[min(self.calls, len(self.states) - 1)]
        )
        self.calls += 1
        return state

    async def query_selector(self, selector):
        return object()


def test_turn_is_not_stuck_on_white() -> None:
    """After 1.e4 the page-FEN path must report Black to move."""
    adapter = ChesscomAdapter()
    page = ScriptedPage(
        [
            # First read: the starting position (seeds the tracker).
            make_state(START_PLACEMENT, 0, None),
            make_state(START_PLACEMENT, 0, None),
            # Second read: the board has moved, the move list has not, and
            # the page still publishes the pre-move FEN.
            make_state(E4_PLACEMENT, 0, chess.STARTING_FEN),
            make_state(E4_PLACEMENT, 0, chess.STARTING_FEN),
            # ...then the page catches up.
            make_state(E4_PLACEMENT, 1, E4_PLACEMENT + " b KQkq e3 0 1"),
        ]
    )

    first = asyncio.run(adapter.read_fen(page))
    assert first.split(" ")[1] == "w", first

    second = asyncio.run(adapter.read_fen(page))
    assert second.split(" ")[1] == "b", second
    assert second.split(" ")[0] == E4_PLACEMENT


def test_turn_from_ply_parity_when_page_publishes_no_fen() -> None:
    """Without a page FEN, the move-list ply count decides -- once it lands."""
    adapter = ChesscomAdapter()
    page = ScriptedPage(
        [
            make_state(START_PLACEMENT, 0, None),
            make_state(START_PLACEMENT, 0, None),
            make_state(E4_PLACEMENT, 0, None),  # board first, list behind
            make_state(E4_PLACEMENT, 0, None),
            make_state(E4_PLACEMENT, 1, None),  # list catches up
        ]
    )

    asyncio.run(adapter.read_fen(page))
    second = asyncio.run(adapter.read_fen(page))
    assert second.split(" ")[1] == "b", second


def test_unchanged_position_does_not_poll() -> None:
    """When no move happened, a read must not sit in the settle loop."""
    adapter = ChesscomAdapter()
    page = ScriptedPage(
        [
            make_state(START_PLACEMENT, 0, None),
            make_state(START_PLACEMENT, 0, None),
            make_state(START_PLACEMENT, 0, None),
            make_state(START_PLACEMENT, 0, None),
        ]
    )

    asyncio.run(adapter.read_fen(page))
    calls_after_first = page.calls
    asyncio.run(adapter.read_fen(page))

    # Exactly two DOM reads per settled position: no settle polling.
    assert page.calls - calls_after_first == 2, page.calls
