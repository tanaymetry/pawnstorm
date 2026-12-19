"""Thin board adapter.

A board adapter turns the DOM into a FEN string and clicks squares to make
moves. Concrete adapters (one per target) only change CSS selectors and
DOM-reading helpers; FEN construction, turn handling and the click protocol
live here, so only selectors change between targets.
"""

from __future__ import annotations

import re
from typing import Optional

import chess

from ..errors import BoardError

_PIECE_CLASS_RE = re.compile(r"\b([wb])([pnbrqk])\b", re.IGNORECASE)
_PIECE_TYPES = {
    "p": chess.PAWN,
    "n": chess.KNIGHT,
    "b": chess.BISHOP,
    "r": chess.ROOK,
    "q": chess.QUEEN,
    "k": chess.KING,
}


class BoardAdapter:
    #: Selector for piece elements. Override per target.
    PIECE_SELECTOR = ".piece"
    #: Selector template for a square; ``{square}`` is an algebraic square
    #: like ``e4``. Override per target.
    SQUARE_SELECTOR = ".square-{square}"

    def __init__(self) -> None:
        # Fallback side to move when the page does not expose it.
        self.turn = chess.WHITE

    # -- DOM primitives -------------------------------------------------
    async def piece_elements(self, page):
        return await page.query_selector_all(self.PIECE_SELECTOR)

    async def get_attribute(self, element, name: str):
        return await element.get_attribute(name)

    async def square_element(self, page, square: str):
        selector = self.SQUARE_SELECTOR.format(square=square)
        return await page.query_selector(selector)

    # -- reading --------------------------------------------------------
    def parse_piece(self, classes: Optional[str]):
        """Return ``(color, piece_type)`` from a class string like ``wp`` or ``bK``.

        Returns ``None`` when no piece token is found.
        """
        if not classes:
            return None
        match = _PIECE_CLASS_RE.search(classes)
        if not match:
            return None
        color = chess.WHITE if match.group(1).lower() == "w" else chess.BLACK
        piece_type = _PIECE_TYPES[match.group(2).lower()]
        return color, piece_type

    async def read_board(self, page) -> chess.Board:
        """Build a python-chess board from the pieces currently in the DOM."""
        board = chess.Board.empty()
        for element in await self.piece_elements(page):
            square_name = await self.get_attribute(element, "data-square")
            if not square_name:
                continue
            try:
                square = chess.parse_square(square_name)
            except ValueError:
                continue
            parsed = self.parse_piece(await self.get_attribute(element, "class"))
            if parsed is None:
                continue
            color, piece_type = parsed
            board.set_piece_at(square, chess.Piece(piece_type, color))
        return board

    async def read_turn(self, page) -> Optional[str]:
        """Side to move ('w'/'b') or ``None`` when the page does not expose it.

        The base implementation reads turn from ``window._pawnstorm.fen`` when
        the page exposes it. A chess.com-style adapter would override this to
        read a turn indicator from the DOM instead.
        """
        exposed = await page.evaluate(
            "(function () {\n"
            "  var p = window._pawnstorm;\n"
            "  return p && p.fen ? p.fen.split(' ')[1] : null;\n"
            "})()"
        )
        return exposed if exposed in ("w", "b") else None

    async def read_fen(self, page) -> str:
        """Read the board from the DOM and return a FEN string.

        Raises :class:`BoardError` if the pieces describe an invalid position
        (e.g. a missing king), so a broken DOM read fails loudly here instead
        of crashing the engine later.
        """
        board = await self.read_board(page)
        turn = await self.read_turn(page)
        if turn is not None:
            board.turn = chess.BLACK if turn == "b" else chess.WHITE
        else:
            board.turn = self.turn
        status = board.status()
        if status:
            raise BoardError(
                f"invalid position read from DOM (status={status}): {board.fen()}"
            )
        return board.fen()

    # -- clicking -------------------------------------------------------
    async def click_square(self, page, square: str) -> None:
        """Click a single algebraic square (e.g. ``e4``)."""
        element = await self.square_element(page, square)
        if element is None:
            raise BoardError(f"square not found: {square}")
        await element.click()

    async def select_square(self, page, square: str) -> None:
        """Click a square with the intent of selecting the piece on it.

        The default is just a click; sites that render legal-move hints after
        a selection override this to wait until the selection really took
        hold before the destination is clicked.
        """
        await self.click_square(page, square)

    async def after_move(self, page, move=None) -> None:
        """Hook run after the destination click, before the move is confirmed.

        Sites that open a follow-up dialog (chess.com's promotion picker, for
        instance) resolve it here; the default does nothing.
        """

    # -- game state -----------------------------------------------------
    async def is_game_over(self, page) -> bool:
        exposed = await page.evaluate(
            "(function () {\n"
            "  var p = window._pawnstorm;\n"
            "  return p && typeof p.over !== 'undefined' ? p.over : null;\n"
            "})()"
        )
        return exposed is True
