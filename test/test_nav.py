"""Adapter reads must survive a page navigation.

Clicking a link mid-run (login, for instance) destroys the JS execution
context that ``page.evaluate`` is using. ``ChesscomAdapter`` wraps every
DOM read so this becomes a ``BoardError`` the runner can retry, never a raw
Playwright exception.

These tests use a stub page, so they need no browser and run in ms.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from pawnstorm.board.chesscom import ChesscomAdapter, _eval
from pawnstorm.errors import BoardError

#: The exact message Playwright produced when login was clicked mid-read.
NAV_ERROR = (
    "Page.evaluate: Execution context was destroyed, most likely "
    "because of a navigation"
)


_MISSING = object()


class StubPage:
    """A page whose ``evaluate`` fails a scripted number of times."""

    def __init__(self, failures=None, value=_MISSING) -> None:
        #: Exceptions to raise, one per call (popped); none means success.
        self.failures = list(failures or [])
        #: Value to return once the failures are spent.
        self.value = {"pieces": []} if value is _MISSING else value
        self.calls = 0

    async def evaluate(self, expression):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return self.value

    async def query_selector(self, selector):
        return object()  # pretend the board is back


def test_navigation_error_is_retried() -> None:
    """A mid-read navigation retries and then succeeds."""
    page = StubPage(failures=[RuntimeError(NAV_ERROR)])
    result = asyncio.run(_eval(page, "() => 1"))
    assert result == {"pieces": []}
    assert page.calls == 2  # failed once, retried once


def test_unrelated_errors_are_not_swallowed() -> None:
    """A genuine JS/Playwright error must propagate immediately."""
    page = StubPage(failures=[RuntimeError("some real failure")])
    with pytest.raises(RuntimeError, match="some real failure"):
        asyncio.run(_eval(page, "() => 1"))
    assert page.calls == 1  # no pointless retries


def test_persistent_navigation_raises_board_error() -> None:
    """If the page never comes back, raise the runner's own error type."""
    page = StubPage(failures=[RuntimeError(NAV_ERROR)] * 3)
    with pytest.raises(BoardError, match="navigated away"):
        asyncio.run(_eval(page, "() => 1"))
    assert page.calls == 3


def test_missing_board_is_a_board_error() -> None:
    """On a page with no board (e.g. /login) the read reports that."""
    # _READ_JS returns null when wc-chess-board is absent.
    page = StubPage(value=None)
    with pytest.raises(BoardError, match="not found"):
        asyncio.run(ChesscomAdapter().read_state(page))
