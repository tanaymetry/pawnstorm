"""chessboard.js-style board adapter.

Pieces are ``.piece`` elements with a ``data-square`` attribute and
``wp``/``bk``-style color-plus-piece classes; squares are ``.square-e4``.
Only selectors differ from the base adapter.
"""

from __future__ import annotations

from .base import BoardAdapter


class ChessboardJsAdapter(BoardAdapter):
    PIECE_SELECTOR = ".piece"
    SQUARE_SELECTOR = ".square-{square}"
