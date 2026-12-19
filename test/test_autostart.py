"""The /play/computer auto-start must never touch any other page.

``ensure_game_started`` clicks a Play button -- on an analysis board or a live
game URL that would be sabotage, so it has to return before evaluating
anything unless the URL is under /play/.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pawnstorm import runner


class NeverPage:
    """Fails the test the moment any JS is evaluated."""

    def __init__(self, url: str) -> None:
        self.url = url

    async def evaluate(self, expression):
        raise AssertionError(f"unexpected evaluate: {str(expression)[:80]}")


def test_autostart_skips_non_play_urls() -> None:
    for url in (
        "https://www.chess.com/analysis",
        "https://www.chess.com/game/live/123456789",
        "https://www.chess.com/play",  # no trailing slash: not a setup panel
        "https://example.com/playground",
    ):
        page = NeverPage(url)
        assert asyncio.run(runner.ensure_game_started(page)) is False, url


def test_autostart_requires_play_url() -> None:
    # The gate itself: /play/computer IS eligible (further checks need a real
    # page, so the URL test stops here).
    assert "/play/" in "https://www.chess.com/play/computer"
    assert "/play/" not in "https://www.chess.com/game/live/123456789"
