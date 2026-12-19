"""Player loop: read FEN, ask the engine, click source then destination."""

from __future__ import annotations

import asyncio
import random
from typing import Callable, Optional, Tuple

import chess

from ..board.base import BoardAdapter
from ..engine.stockfish import StockfishEngine

MoveResult = Tuple[Optional[chess.Move], Optional[str]]


class Player:
    """One side of a game. Derives side-to-move from the FEN and plays via clicks."""

    def __init__(
        self,
        page,
        color,
        adapter: BoardAdapter,
        engine: StockfishEngine,
        name: str = "",
        delays: Tuple[float, float] = (0.05, 0.25),
        time_limit: float = 1.0,
        think: Optional[Tuple[float, float]] = None,
        hesitation_p: float = 0.12,
        hesitation: Tuple[float, float] = (1.2, 3.5),
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.page = page
        self.should_stop = should_stop
        # Accepts "white"/"b" style strings as well as chess.Color booleans.
        if isinstance(color, str):
            is_white = color.strip().lower().startswith("w")
        else:
            is_white = bool(color)
        self.color = chess.WHITE if is_white else chess.BLACK
        self.name = name or ("White" if self.color == chess.WHITE else "Black")
        self.adapter = adapter
        self.engine = engine
        #: Gap between the source and destination clicks.
        self.min_delay, self.max_delay = delays
        #: "Thinking" pause taken before touching the board. Defaults to the
        #: click gap; real games want something longer and less robotic.
        self.think_min, self.think_max = think or delays
        #: Chance of a longer, distracted-looking pause on top of the think
        #: time, and how long that pause lasts.
        self.hesitation_p = hesitation_p
        self.hesitation_min, self.hesitation_max = hesitation
        self.engine.time_limit = time_limit
        self.moves = []

    async def _pause(self) -> None:
        """A short, randomised gap (between clicks, or while waiting)."""
        await asyncio.sleep(random.uniform(self.min_delay, self.max_delay))

    async def _think(self) -> None:
        """Human-like pause before moving: jittered, occasionally much longer."""
        seconds = random.uniform(self.think_min, self.think_max)
        if random.random() < self.hesitation_p:
            seconds += random.uniform(self.hesitation_min, self.hesitation_max)
        await asyncio.sleep(seconds)

    async def current_board(self) -> chess.Board:
        return chess.Board(await self.adapter.read_fen(self.page))

    async def play_turn(self) -> MoveResult:
        """Read the position, get an engine move, click source then destination.

        Returns ``(move, san)`` or ``(None, reason)`` when the game is over.
        """
        board = await self.current_board()
        if board.is_game_over() or await self.adapter.is_game_over(self.page):
            return None, "game over"
        if board.turn != self.color:
            return None, "not our turn"

        move = self.engine.play(board)
        if move is None:
            return None, "resigned"

        from_square = chess.square_name(move.from_square)
        to_square = chess.square_name(move.to_square)

        await self._think()

        # The GUI's Stop button sets this; abandon before touching the board.
        if self.should_stop is not None and self.should_stop():
            return None, "stopped"

        await self.adapter.select_square(self.page, from_square)
        await self._pause()
        await self.adapter.click_square(self.page, to_square)
        await self.adapter.after_move(self.page, move)
        await self._pause()

        san = board.san(move)
        board.push(move)
        self.moves.append((self.name, san, move.uci()))
        return move, san
