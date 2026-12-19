"""Run a Pawnstorm session against chess.com.

One entry point, two callers: the GUI and the CLI. ``run()`` takes a
:class:`~pawnstorm.config.RunConfig`, an ``emit`` callback for every log line,
and an optional ``stop`` event so the GUI's Stop button can end the session
gracefully (the browser and engine are always cleaned up).

The session loop reads the ``wc-chess-board`` DOM, lets Stockfish pick the
moves, and plays them with simulated clicks -- with human-ish, randomised
timing so the rhythm does not give the game away.
"""

from __future__ import annotations

import asyncio
import random
import threading
import time
from typing import Callable, Dict, Optional

import chess

from .board.chesscom import ChesscomAdapter, _eval, _OVER_JS
from .browser import BrowserManager
from .config import RunConfig
from .engine.stockfish import StockfishEngine
from .errors import PawnstormError
from .player.loop import Player

FEN_INPUT = 'input[placeholder*="Paste a PGN"]'

#: Sink for human-readable progress lines.
Emit = Callable[[str], None]


async def dismiss_cookie_banner(page) -> None:
    """Clear a consent overlay if one is in the way (fresh profiles see one)."""
    for text in ("Accept All Cookies", "I Accept", "Accept"):
        try:
            button = page.locator(f'button:has-text("{text}")').first
            if await button.count() and await button.is_visible():
                await button.click(timeout=2000)
                await asyncio.sleep(0.5)
                return
        except Exception:
            continue


async def load_fen(page, adapter: ChesscomAdapter, fen: str) -> None:
    """Load a FEN through the analysis board's PGN/FEN input."""
    try:
        await page.fill(FEN_INPUT, fen)
        await page.press(FEN_INPUT, "Enter")
    except Exception as exc:
        raise PawnstormError(
            "could not find the FEN input -- starting from a position only"
            " works on the analysis board (set Board to 'Analysis board'"
            " or clear the Start FEN)"
        ) from exc
    placement = fen.split(" ")[0]
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        try:
            current = await adapter.read_fen(page)
        except PawnstormError:
            await asyncio.sleep(0.25)
            continue
        if current.split(" ")[0] == placement:
            return
        await asyncio.sleep(0.25)
    raise PawnstormError(f"could not load FEN onto the board: {fen}")


async def flip_board(page, adapter: ChesscomAdapter) -> None:
    """Turn the board upside down (exercises the orientation handling).

    The flip icon stays ``display: none`` until the board controls are
    hovered, so it is activated directly; the result is verified by reading
    the orientation back afterwards.
    """
    before = (await adapter.geometry(page))["flipped"]
    clicked = await _eval(
        page,
        "() => { const b = document.querySelector('button[aria-label=\"Flip Board\"]');"
        " if (!b) return false; b.click(); return true; }",
    )
    if not clicked:
        raise PawnstormError("could not find the board's flip control")
    for _ in range(10):
        await asyncio.sleep(0.2)
        if (await adapter.geometry(page))["flipped"] != before:
            return
    raise PawnstormError("the board did not flip")


#: Click the setup panel's Play button. Only on /play/ URLs, only while the
#: setup signature is present, and only for a Play control in the right half
#: of the window -- the sidebar's "Play" nav link lives on the left and must
#: never be clicked.
_START_JS = r"""
() => {
  const vis = (el) => !!el.getClientRects().length;
  const eq = (t) => (el) => vis(el) && (el.textContent || '').trim().toLowerCase() === t;
  const els = Array.from(document.querySelectorAll('button, [role="button"], a, span'));
  if (!els.some(eq('new game'))) return false;
  const plays = els.filter((el) => eq('play')(el)
    && !el.closest('nav')
    && !/sidebar/i.test(String(el.className))
    && el.getBoundingClientRect().x > window.innerWidth * 0.4);
  if (!plays.length) return false;
  plays.sort((a, b) => b.getBoundingClientRect().x - a.getBoundingClientRect().x);
  plays[0].click();
  return true;
}
"""

#: True once the game is actually running: the Resign control is up, or the
#: setup panel's New Game button is gone.
_RUNNING_JS = r"""
() => {
  const vis = (el) => !!el.getClientRects().length;
  const els = Array.from(document.querySelectorAll('button, [role="button"], a'));
  const txt = (el) => (el.textContent || '').trim().toLowerCase();
  const resign = els.some((el) => vis(el)
    && (/^resign$/i.test(el.getAttribute('aria-label') || '') || txt(el) === 'resign'));
  const setup = els.some((el) => vis(el) && txt(el) === 'new game');
  return resign || !setup;
}
"""


async def ensure_game_started(page, emit: Emit = print) -> bool:
    """Start the game if the page is still on the /play/computer setup panel.

    Without this the bot would try to move on a preview board, and every click
    would silently fail until the run gives up.
    """
    if "/play/" not in page.url:
        return False
    if await _eval(page, _OVER_JS):
        return False  # already finished; the main loop reports it
    if not await _eval(page, _START_JS):
        return False
    emit("  .. started the game (clicked Play)")
    for _ in range(20):
        if await _eval(page, _RUNNING_JS):
            return True
        await asyncio.sleep(0.5)
    return True


#: Draw/takeback offer popups can sit over the board and swallow our clicks.
#: Declined conservatively so the game keeps going; accept or decline those
#: yourself in the window if you would rather answer them.
_OFFER_JS = r"""
() => {
  const vis = (el) => !!el.getClientRects().length;
  const rxOffer = /draw offer|offered a draw|takeback|take back/i;
  const rxNo = /^(decline|reject|deny|no)$/i;
  for (const el of document.querySelectorAll(
    'div, section, [role="dialog"], [class*="popup"], [class*="offer"]'
  )) {
    if (!vis(el)) continue;
    const text = (el.textContent || '').trim();
    if (text.length > 300 || !rxOffer.test(text)) continue;
    const btn = Array.from(el.querySelectorAll('button, [role="button"], a'))
      .find((b) => vis(b)
        && (rxNo.test((b.textContent || '').trim())
          || rxNo.test(b.getAttribute('aria-label') || '')
          || rxNo.test(b.getAttribute('title') || '')));
    if (btn) { btn.click(); return true; }
  }
  return false;
}
"""


async def decline_offer(page) -> bool:
    """Click Decline on a draw/takeback popup, if one is blocking the board."""
    try:
        return bool(await _eval(page, _OFFER_JS))
    except Exception:
        return False


async def game_result(page) -> Optional[str]:
    """Best-effort human-readable result ('You Won!', '0-1', 'Game Aborted')."""
    try:
        return await _eval(
            page,
            r"""() => {
              for (const sel of ['.game-over-modal-title-component',
                                 '.game-over-modal-header-component',
                                 '.game-result', '.result-row']) {
                const el = document.querySelector(sel);
                if (el && el.getClientRects().length) {
                  const t = (el.textContent || '').trim().replace(/\s+/g, ' ');
                  if (t) return t;
                }
              }
              return null;
            }""",
        )
    except Exception:
        return None


async def wait_for_change(
    page,
    adapter: ChesscomAdapter,
    previous: str,
    timeout: float,
    stop: Optional[threading.Event] = None,
) -> Optional[str]:
    """Wait until the board's placement differs from ``previous``."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop is not None and stop.is_set():
            return None
        try:
            fen = await adapter.read_fen(page)
        except PawnstormError:
            await asyncio.sleep(0.2)
            continue
        if fen.split(" ")[0] != previous.split(" ")[0]:
            return fen
        await asyncio.sleep(0.2)
    return None


async def run(
    config: RunConfig,
    emit: Emit = print,
    stop: Optional[threading.Event] = None,
) -> None:
    """Play according to ``config``, reporting progress through ``emit``.

    Raises :class:`PawnstormError` for operational failures (missing board,
    stall, unloadable FEN); everything is cleaned up on the way out.
    """

    def stopped() -> bool:
        return stop is not None and stop.is_set()

    async with BrowserManager(
        user_data_dir=config.session,
        headless=config.headless,
        storage_state=config.storage_state,
    ) as browser:
        page = await browser.new_page()

        async def _dismiss(dialog) -> None:
            # Never let a site dialog stall the Playwright call waiting on it.
            await dialog.dismiss()

        page.on("dialog", _dismiss)

        if config.cookies:
            cookies = []
            for item in config.cookies:
                if "=" not in item:
                    raise PawnstormError(
                        f"cookie expects NAME=VALUE, got {item!r}"
                    )
                name, value = item.split("=", 1)
                cookies.append(
                    {
                        "name": name.strip(),
                        "value": value,
                        "domain": ".chess.com",
                        "path": "/",
                    }
                )
            await page.context.add_cookies(cookies)
            emit(f"loaded {len(cookies)} cookie(s) into the session")

        await page.goto(config.url, wait_until="domcontentloaded", timeout=60_000)
        await dismiss_cookie_banner(page)
        # On a login page this blocks until you finish logging in; on a game
        # URL it blocks until the game actually starts.
        try:
            await page.wait_for_selector("wc-chess-board", timeout=300_000)
        except Exception as exc:
            raise PawnstormError(
                f"no board appeared at {config.url} within 5 minutes -- open the"
                " game page (or start the game) first, then run the bot"
            ) from exc
        await ensure_game_started(page, emit)

        if config.save_session:
            await browser.save_session(config.save_session)
            emit(f"session saved to {config.save_session}")

        start_fen = config.fen or chess.STARTING_FEN
        adapter = ChesscomAdapter(start_fen=start_fen)
        if config.fen:
            await load_fen(page, adapter, config.fen)
        if config.flip:
            await flip_board(page, adapter)

        engine = StockfishEngine(time_limit=config.time_limit)
        engine.start()

        players: Dict[chess.Color, Player] = {}
        color = config.color
        if color == "auto":
            # chess.com puts you at the bottom, so the orientation says which
            # side you are playing.
            geo = await adapter.geometry(page)
            color = "black" if geo["flipped"] else "white"
            emit(f"auto-detected side: {color}")
        sides = ("white", "black") if color == "both" else (color,)
        for side in sides:
            side_color = chess.WHITE if side == "white" else chess.BLACK
            players[side_color] = Player(
                page,
                side_color,
                adapter,
                engine,
                delays=(0.12, 0.45),
                time_limit=config.time_limit,
                think=tuple(config.think),
                hesitation=tuple(config.hesitation),
                should_stop=(stop.is_set if stop is not None else None),
            )

        emit(f"playing {config.url} as {', '.join(sides)}")
        plies = 0
        failures = 0
        waiting = False
        last_placement = None
        last_change = time.monotonic()
        login_until: Optional[float] = None
        try:
            while plies < config.max_plies:
                if stopped():
                    emit("stopped")
                    break
                try:
                    fen = await adapter.read_fen(page)
                except PawnstormError as exc:
                    if "login" in page.url.lower():
                        # You are logging in mid-run: wait patiently instead
                        # of counting this as a failure.
                        if login_until is None:
                            login_until = time.monotonic() + 300.0
                            emit(
                                "  .. you are on the login page; finish logging"
                                " in and the bot resumes by itself"
                            )
                        if time.monotonic() > login_until:
                            raise PawnstormError(
                                "still on the login page -- log in first, then"
                                " run the bot from the board"
                            ) from exc
                        last_placement = None  # restart the stall clock after
                        await asyncio.sleep(2.0)
                        continue
                    login_until = None
                    # A read that lands mid-animation can be momentarily
                    # illegal; back off and try again rather than crash.
                    failures += 1
                    emit(
                        f"  ! could not read the board on {page.url}"
                        f" ({exc}); retrying"
                    )
                    if failures > 8:
                        raise PawnstormError(
                            f"no chess.com board found at {page.url} --"
                            " go back to the board (e.g. /analysis) and rerun"
                        ) from exc
                    await asyncio.sleep(0.5)
                    continue
                login_until = None
                board = chess.Board(fen)
                if board.is_game_over() or await adapter.is_game_over(page):
                    outcome = board.outcome(claim_draw=True)
                    detail = await game_result(page)
                    if outcome:
                        suffix = f" ({detail})" if detail else ""
                        emit(f"game over: {outcome}{suffix}")
                    else:
                        fallback = "resignation / timeout / abandonment"
                        emit(f"game over: {detail or fallback}")
                    break

                placement = fen.split(" ")[0]
                if placement != last_placement:
                    last_placement = placement
                    last_change = time.monotonic()
                elif (
                    board.turn in players
                    and time.monotonic() - last_change > config.stall_timeout
                ):
                    # Only our own moves are expected to change the position.
                    # While waiting for the opponent a long think is normal,
                    # so the stall clock only runs on our turn.
                    raise PawnstormError(
                        f"stalled: it has been our turn for "
                        f"{config.stall_timeout:.0f}s and the position has not"
                        " changed"
                    )

                player = players.get(board.turn)
                if player is None:
                    # Not our side: wait for the opponent/human to move.
                    if not waiting:
                        waiting = True
                        emit("  .. waiting for the opponent to move")
                    await asyncio.sleep(random.uniform(0.5, 1.6))
                    continue
                waiting = False

                try:
                    move, san = await player.play_turn()
                except PawnstormError as exc:
                    failures += 1
                    emit(f"  ! click failed ({exc}); retrying")
                    if failures > 8:
                        raise
                    await asyncio.sleep(random.uniform(0.4, 1.2))
                    continue

                if move is None:
                    if san == "stopped":
                        emit("stopped")
                        break
                    if san in ("game over", "resigned"):
                        emit(f"stopping: {san}")
                        break
                    # "not our turn" -- the DOM read raced the opponent's move.
                    await asyncio.sleep(random.uniform(0.4, 1.4))
                    continue

                landed = await wait_for_change(
                    page, adapter, fen, timeout=8.0, stop=stop
                )
                if landed is None:
                    if stopped():
                        emit("stopped")
                        break
                    # A draw/takeback popup may be sitting on the board.
                    if await decline_offer(page):
                        emit("  .. declined an offer popup")
                    failures += 1
                    emit(f"  ! {san} never appeared on the board; retrying")
                    if failures > 8:
                        raise PawnstormError("moves are not registering")
                    continue

                failures = 0
                plies += 1
                emit(
                    f"{plies:3d}. {player.name:5s} {san:10s} {move.uci():7s} {landed}"
                )
            else:
                emit(f"reached {config.max_plies} plies")
        finally:
            engine.close()
            if config.save_session:
                # Refresh the export with anything that changed during the run
                # (cookies renewed while you played, for instance).
                try:
                    await browser.save_session(config.save_session)
                except Exception as exc:
                    emit(f"  ! could not save session: {exc}")
