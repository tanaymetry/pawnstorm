"""Pawnstorm vs Pawnstorm self-play test.

Serves the chessboard.js test page on localhost:8000, runs two Pawnstorm
players (one per side) against each other, logs every move, and asserts
after each move that the FEN read from the DOM matches window._pawnstorm.fen.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.async_api import async_playwright

from pawnstorm.board.chessboardjs import ChessboardJsAdapter
from pawnstorm.browser import BrowserManager
from pawnstorm.engine.stockfish import StockfishEngine
from pawnstorm.player.loop import Player

PORT = 8000
TEST_DIR = Path(__file__).resolve().parent
MAX_PLIES = 120


async def main() -> None:
    headless = os.environ.get("HEADLESS", "0") == "1"

    # Serve the test page on localhost:8000 (harmless if already served).
    server = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(PORT)],
        cwd=str(TEST_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    await asyncio.sleep(1.0)

    try:
        async with BrowserManager(headless=headless) as browser:
            page = await browser.new_page()
            await page.goto(
                f"http://localhost:{PORT}/index.html", wait_until="domcontentloaded"
            )

            adapter = ChessboardJsAdapter()
            engine = StockfishEngine(time_limit=0.6)
            engine.start()

            white = Player(page, "white", adapter, engine)
            black = Player(page, "black", adapter, engine)

            plies = 0
            try:
                while plies < MAX_PLIES:
                    for player in (white, black):
                        prev_fen = await page.evaluate("window._pawnstorm.fen")
                        move, san = await player.play_turn()
                        if move is None:
                            print(f"{player.name}: {san or 'game over'}")
                            return

                        # Wait for the page to apply the clicked move.
                        await page.wait_for_function(
                            "(arg) => window._pawnstorm.fen !== arg",
                            arg=prev_fen,
                            timeout=5000,
                        )

                        dom_fen = await adapter.read_fen(page)
                        window_fen = await page.evaluate("window._pawnstorm.fen")
                        assert dom_fen == window_fen, (
                            f"FEN mismatch after {san}:\n"
                            f"  DOM:   {dom_fen}\n"
                            f"  Page:  {window_fen}"
                        )

                        print(
                            f"{plies + 1:3d}. {player.name:5s} {san:8s} "
                            f"{move.uci()}  {window_fen}"
                        )
                        plies += 1
            finally:
                engine.close()
            print("Max plies reached (draw).")
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()


if __name__ == "__main__":
    asyncio.run(main())
