"""chess.com board adapter (``<wc-chess-board>``).

chess.com renders the board as a ``wc-chess-board`` custom element whose
light-DOM children are the pieces:

.. code-block:: html

    <div class="piece wp square-42"></div>

Two things differ from the chessboard.js page, which is why this adapter
overrides more than just selectors:

* **squares live in the class**, as ``square-XY`` where ``X`` is the *file*
  index (``a`` = 1 … ``h`` = 8) and ``Y`` the rank -- ``square-54`` is e4.
  Empty squares have no element at all, so moves are clicked at coordinates
  computed from the board rectangle and its orientation.
* **side to move is not exposed as a turn indicator**; it is derived from the
  move-list ply count (even = the starting side), or from the complete FEN
  chess.com publishes in a ``[fen]`` attribute whenever its placement matches
  what we read off the board.

The board also has no ``window._pawnstorm``-style test hooks, so game-over
detection combines python-chess's terminal-position checks with a couple of
chess.com result-UI selectors.
"""

from __future__ import annotations

import asyncio
import random
import re
import time
from typing import Dict, Optional

import chess

from ..errors import BoardError
from .base import BoardAdapter

_FILES = "abcdefgh"

#: ``square-54`` -> file digit 5 (e), rank digit 4.
_SQUARE_CLASS_RE = re.compile(r"\bsquare-(\d)(\d)\b")

#: Messages Playwright produces when the page navigated (or is navigating)
#: underneath a ``page.evaluate`` call. Clicking a link -- login, say --
#: reloads the page and destroys the JS execution context mid-read.
_NAV_RE = re.compile(
    r"Execution context was destroyed|Cannot find context|Target closed"
    r"|frame (was )?detached|most likely because of a navigation",
    re.IGNORECASE,
)


async def _eval(page, expression):
    """Run ``expression`` in the page, tolerating a navigation mid-read.

    Instead of crashing when the page reloads underneath us, wait for the
    board to render again and retry. If it never comes back, raise a
    ``BoardError`` -- a ``PawnstormError`` the runner already knows how to
    report and retry.
    """
    last: Optional[Exception] = None
    for attempt in range(3):
        try:
            return await page.evaluate(expression)
        except Exception as exc:
            if not _NAV_RE.search(str(exc)):
                raise
            last = exc
            if attempt == 2:
                break
            # Give the next page up to ~5s to show the board again.
            for _ in range(10):
                await asyncio.sleep(0.5)
                try:
                    if await page.query_selector("wc-chess-board"):
                        break
                except Exception:
                    continue
    raise BoardError(
        "the page navigated away while it was being read "
        "(log in first, then run the bot from the board page)"
    ) from last

#: One atomic DOM read: piece class strings, the full FEN chess.com sometimes
#: exposes in a ``[fen]`` attribute, and the move-list ply count.
_READ_JS = r"""
() => {
  const board = document.querySelector('wc-chess-board');
  if (!board) return null;
  const pieces = [];
  board.querySelectorAll('.piece').forEach((el) => {
    if (!el.getClientRects().length) return;   // skip pooled/hidden leftovers
    pieces.push(el.getAttribute('class') || '');
  });
  const fenEl = document.querySelector('[fen]');
  const ml = document.querySelector('wc-move-list, wc-simple-move-list');
  let plies = 0;
  if (ml) {
    plies = ml.querySelectorAll('.main-line-ply').length;
    if (!plies) plies = ml.querySelectorAll('.node').length;
  }
  return {
    pieces: pieces,
    exposedFen: fenEl ? fenEl.getAttribute('fen') : null,
    plies: plies
  };
}
"""

#: Board rectangle plus orientation. Orientation comes from the coordinates
#: overlay (the file labels sit along the bottom edge); if that is missing we
#: fall back to comparing a known piece's rectangle against where it would
#: sit with the board unflipped.
_ORIENT_JS = r"""
() => {
  const board = document.querySelector('wc-chess-board');
  if (!board) return null;
  const r = board.getBoundingClientRect();
  let flipped = null;
  let aX = null;
  let eightY = null;
  board.querySelectorAll('svg.coordinates text').forEach((t) => {
    const label = (t.textContent || '').trim();
    const b = t.getBBox();
    if (label === 'a' && b.y > 88) aX = b.x;
    if (label === '8' && b.x < 14) eightY = b.y;
  });
  if (aX !== null) flipped = aX > 50;
  else if (eightY !== null) flipped = eightY > 50;
  if (flipped === null) {
    const p = board.querySelector('.piece');
    const m = p ? (p.getAttribute('class') || '').match(/square-(\d)(\d)/) : null;
    if (m) {
      const cell = r.width / 8;
      const pr = p.getBoundingClientRect();
      const cx = pr.x + pr.width / 2;
      const cy = pr.y + pr.height / 2;
      const ex = r.x + (parseInt(m[1], 10) - 0.5) * cell;
      const ey = r.y + (8 - parseInt(m[2], 10) + 0.5) * cell;
      flipped = Math.abs(cx - ex) > cell / 2 || Math.abs(cy - ey) > cell / 2;
    }
  }
  return {x: r.x, y: r.y, w: r.width, h: r.height, flipped: flipped === true};
}
"""

#: chess.com's end-of-game UI, verified against a real finished game: the
#: ``game-over-modal-*`` dialog (resignations, flags, timeouts) plus the score
#: chess.com leaves behind in the move list once that dialog is dismissed.
#: The position itself already covers checkmate and stalemate; this catches
#: everything that ends a game without changing the pieces.
_OVER_JS = r"""
() => {
  const visible = (el) => !!el.getClientRects().length;
  const modal = document.querySelector('[class*="game-over-modal"]');
  if (modal && visible(modal)) return true;
  const score = /^(1-0|0-1|\u00bd-\u00bd|1\/2-1\/2)$/;
  for (const sel of ['.game-result', '.result-row']) {
    const el = document.querySelector(sel);
    if (el && visible(el) && score.test((el.textContent || '').trim())) return true;
  }
  for (const el of document.querySelectorAll('button, [role="button"], a')) {
    if (!visible(el)) continue;
    const t = (el.textContent || '').trim().toLowerCase();
    if (t === 'rematch' || t === 'play again') return true;
  }
  return false;
}
"""


class ChesscomAdapter(BoardAdapter):
    """Reads ``wc-chess-board`` DOM and clicks computed square coordinates."""

    #: Pieces are scoped to the board so captured-piece trays and move-list
    #: icons are never mistaken for board pieces.
    PIECE_SELECTOR = "wc-chess-board .piece"
    #: Empty squares have no element, so ``square_element`` translates the
    #: algebraic name into chess.com's ``square-XY`` class instead.
    SQUARE_SELECTOR = "wc-chess-board .square-{square}"

    def __init__(self, start_fen: str = chess.STARTING_FEN) -> None:
        super().__init__()
        #: Position the page was loaded from -- needed to turn the move-list
        #: ply count into a side to move for non-standard starting positions.
        self.start_fen = start_fen
        #: Placement/ply count of the previous read, used to notice that a
        #: move just happened (see ``_settle_turn``).
        self._last_placement: Optional[str] = None
        self._last_plies: Optional[int] = None

    # -- square naming --------------------------------------------------
    @staticmethod
    def square_class(square: str) -> str:
        """``e4`` -> ``square-54`` (file digit first, then rank)."""
        return f"square-{_FILES.index(square[0]) + 1}{square[1]}"

    async def square_element(self, page, square: str):
        return await page.query_selector(f"wc-chess-board .{self.square_class(square)}")

    # -- reading --------------------------------------------------------
    async def read_state(self, page) -> Dict:
        """Atomic DOM read, repeated until the piece placement is stable.

        Two identical consecutive reads mean we did not land in the middle of
        a move animation (chess.com animates for ~180ms).
        """
        previous: Optional[tuple] = None
        state: Optional[Dict] = None
        for _ in range(6):
            state = await _eval(page, _READ_JS)
            if state is None:
                raise BoardError("chess.com board (wc-chess-board) not found")
            key = tuple(sorted(state["pieces"]))
            if previous is not None and key == previous:
                return state
            previous = key
            await asyncio.sleep(0.08)
        return state  # type: ignore[return-value]

    def board_from_state(self, state: Dict) -> chess.Board:
        """Build a python-chess board from the piece class strings."""
        board = chess.Board.empty()
        for classes in state.get("pieces") or []:
            match = _SQUARE_CLASS_RE.search(classes)
            if not match:
                continue
            file_index = int(match.group(1))
            rank = int(match.group(2))
            if not 1 <= file_index <= 8 or not 1 <= rank <= 8:
                continue
            parsed = self.parse_piece(classes)
            if parsed is None:
                continue
            color, piece_type = parsed
            board.set_piece_at(
                chess.square(file_index - 1, rank - 1),
                chess.Piece(piece_type, color),
            )
        return board

    def turn_from_state(self, state: Dict, placement: str) -> str:
        """Side to move: page-published FEN when it matches, else ply parity."""
        exposed = state.get("exposedFen") or ""
        parts = exposed.split(" ")
        if len(parts) >= 2 and parts[0] == placement:
            return parts[1]
        plies = int(state.get("plies") or 0)
        start_turn = "w"
        if self.start_fen:
            start_parts = self.start_fen.split(" ")
            if len(start_parts) >= 2 and start_parts[1] in ("w", "b"):
                start_turn = start_parts[1]
        if plies % 2:
            start_turn = "b" if start_turn == "w" else "w"
        return start_turn

    async def read_board(self, page) -> chess.Board:
        return self.board_from_state(await self.read_state(page))

    async def read_turn(self, page) -> Optional[str]:
        state = await self._read_consistent(page)
        return self.turn_from_state(state, self.board_from_state(state).board_fen())

    async def _read_consistent(self, page) -> Dict:
        """Read the DOM, then make sure the side to move matches the board.

        chess.com repaints the board first and catches the move list (and its
        own ``[fen]``) up a beat later, so a read taken right after a move can
        pair the *new* placement with the *previous* side to move -- which is
        how the turn field could come back stuck on ``w``. When the placement
        has changed since our last read a move just happened, so poll until
        the page publishes a FEN for this exact position, or the ply count
        moves (the move list caught up), before trusting either source.
        """
        state = await self.read_state(page)
        placement = self.board_from_state(state).board_fen()
        moved = self._last_placement is not None and placement != self._last_placement

        deadline = time.monotonic() + 1.5
        while moved and time.monotonic() < deadline:
            parts = str(state.get("exposedFen") or "").split(" ")
            if len(parts) >= 2 and parts[0] == placement:
                break  # the page agrees about exactly this position
            plies = int(state.get("plies") or 0)
            if self._last_plies is not None and plies != self._last_plies:
                break  # the move list caught up with the board
            await asyncio.sleep(0.1)
            fresh = await _eval(page, _READ_JS)
            if fresh is None:
                break
            state = fresh
            placement = self.board_from_state(fresh).board_fen()

        self._last_placement = placement
        self._last_plies = int(state.get("plies") or 0)
        return state

    @staticmethod
    def castling_rights(board: chess.Board) -> int:
        """Castling rights implied by the piece placement.

        python-chess does not infer these from a board built square by square,
        and without them the engine would never castle.
        """
        rights = 0
        king = chess.Piece(chess.KING, chess.WHITE)
        rook = chess.Piece(chess.ROOK, chess.WHITE)
        if board.piece_at(chess.E1) == king:
            if board.piece_at(chess.A1) == rook:
                rights |= chess.BB_A1
            if board.piece_at(chess.H1) == rook:
                rights |= chess.BB_H1
        king = chess.Piece(chess.KING, chess.BLACK)
        rook = chess.Piece(chess.ROOK, chess.BLACK)
        if board.piece_at(chess.E8) == king:
            if board.piece_at(chess.A8) == rook:
                rights |= chess.BB_A8
            if board.piece_at(chess.H8) == rook:
                rights |= chess.BB_H8
        return rights

    async def read_fen(self, page) -> str:
        state = await self._read_consistent(page)
        board = self.board_from_state(state)
        placement = board.board_fen()

        exposed = state.get("exposedFen") or ""
        parts = exposed.split(" ")
        if len(parts) >= 2 and parts[0] == placement:
            # The page publishes a complete FEN for exactly the position we
            # see, so castling, en passant and counters come for free.
            fen = exposed
        else:
            turn = self.turn_from_state(state, placement)
            board.turn = chess.BLACK if turn == "b" else chess.WHITE
            board.castling_rights = self.castling_rights(board)
            board.ep_square = None
            board.halfmove_clock = 0
            board.fullmove_number = 1
            fen = board.fen()

        try:
            parsed = chess.Board(fen)
        except ValueError as exc:
            raise BoardError(f"unusable FEN read from chess.com DOM: {fen!r} ({exc})") from exc
        status = parsed.status()
        if status:
            raise BoardError(
                f"invalid position read from DOM (status={status}): {parsed.fen()}"
            )
        return parsed.fen()

    # -- clicking -------------------------------------------------------
    async def geometry(self, page) -> Dict:
        """Board rectangle and orientation in viewport pixels."""
        await _eval(
            page,
            "() => { const b = document.querySelector('wc-chess-board');"
            " if (b) b.scrollIntoView({block: 'center'}); }",
        )
        geo = await _eval(page, _ORIENT_JS)
        if not geo or not geo.get("w"):
            raise BoardError("chess.com board geometry unavailable")
        return geo

    @staticmethod
    def cell(square: str, flipped: bool) -> tuple:
        """Algebraic square -> (column, row) index of the visual cell."""
        file_index = _FILES.index(square[0]) + 1
        rank = int(square[1])
        if flipped:
            return 8 - file_index, rank - 1
        return file_index - 1, 8 - rank

    async def click_square(self, page, square: str) -> None:
        """Click a square at computed coordinates, the way a human would.

        chess.com overlays the board with an SVG, so element clicks are
        unreliable; raw pointer input at the cell's centre (with a little
        wander on the way in) always lands.
        """
        geo = await self.geometry(page)
        column, row = self.cell(square, bool(geo["flipped"]))
        cell = geo["w"] / 8.0
        centre_x = geo["x"] + (column + 0.5) * cell
        centre_y = geo["y"] + (row + 0.5) * cell

        approach_x = centre_x + random.uniform(-0.7, 0.7) * cell
        approach_y = centre_y + random.uniform(-0.7, 0.7) * cell
        await page.mouse.move(approach_x, approach_y)
        await asyncio.sleep(random.uniform(0.03, 0.12))

        click_x = centre_x + random.uniform(-0.28, 0.28) * cell
        click_y = centre_y + random.uniform(-0.28, 0.28) * cell
        await page.mouse.move(click_x, click_y)
        await asyncio.sleep(random.uniform(0.02, 0.09))
        await page.mouse.click(click_x, click_y)

    async def hint_squares(self, page) -> set:
        """Squares chess.com currently offers as legal destinations."""
        squares = await _eval(
            page,
            "() => Array.from(document.querySelectorAll("
            "'wc-chess-board .hint, wc-chess-board .capture-hint'))"
            ".map((e) => ((e.getAttribute('class') || '').match(/square-\\d\\d/) || [''])[0])"
        )
        return {s for s in squares if s}

    async def select_square(self, page, square: str) -> None:
        """Click a piece and wait for its legal-move hints to show up.

        chess.com needs a beat between the click and the hint render; clicking
        the destination before that deselects the piece again, so the wait (and
        one retry) is what makes the move land.
        """
        before = await self.hint_squares(page)
        for _ in range(2):
            await self.click_square(page, square)
            deadline = time.monotonic() + 1.2
            while time.monotonic() < deadline:
                current = await self.hint_squares(page)
                if current and current != before:
                    return
                await asyncio.sleep(0.06)

    async def after_move(self, page, move=None) -> None:
        """Pick a promotion piece when the destination square asked for one."""
        if move is None or getattr(move, "promotion", None) is None:
            return
        queen = None
        for _ in range(20):  # up to ~1s for the picker to render
            try:
                queen = await page.query_selector(
                    ".promotion-window--visible .promotion-piece.wq"
                )
            except Exception:
                # Navigated (or the page went away) while picking a piece;
                # the runner's move confirmation will retry the whole move.
                return
            if queen is not None:
                break
            await asyncio.sleep(0.05)
        if queen is None:
            return
        try:
            box = await queen.bounding_box()
        except Exception:
            return
        if not box:
            return
        x = box["x"] + box["width"] * random.uniform(0.3, 0.7)
        y = box["y"] + box["height"] * random.uniform(0.3, 0.7)
        try:
            await page.mouse.move(x, y)
            await asyncio.sleep(random.uniform(0.05, 0.2))
            await page.mouse.click(x, y)
        except Exception:
            return

    # -- game state -----------------------------------------------------
    async def is_game_over(self, page) -> bool:
        try:
            board = chess.Board(await self.read_fen(page))
        except (BoardError, ValueError):
            return False
        # Automatic endings only (mate, stalemate, insufficient material,
        # 75-move): a merely *claimable* draw needs a button click chess.com
        # expects from a human, so in a real game the bot plays on instead of
        # walking away from a live position.
        if board.is_game_over():
            return True
        try:
            return bool(await _eval(page, _OVER_JS))
        except Exception:
            return False
