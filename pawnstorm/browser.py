"""Browser management with a persistent Playwright context.

A persistent context keeps cookies and localStorage between runs, so the
chess.com adapter reuses a login session. The same state can also be moved
around as a portable file: ``save_session()`` writes it out, and
``storage_state=`` reads one back (see ``context.storage_state()``).
"""

from __future__ import annotations

import json
import os
from typing import Optional

from playwright.async_api import async_playwright, BrowserContext, Page

from .errors import PawnstormError

#: Playwright's default launch args include ``--enable-automation``, which
#: sets ``navigator.webdriver`` -- the single loudest bot signal, and what
#: gets the browser bounced by Cloudflare on chess.com's login page.
STEALTH_ARGS = ["--disable-blink-features=AutomationControlled"]

#: Runs before any page script: make the webdriver property look ordinary.
STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
"""


class BrowserManager:
    def __init__(
        self,
        user_data_dir: str = "~/.pawnstorm-session",
        headless: bool = False,
        storage_state: Optional[str] = None,
        channel: Optional[str] = "chrome",
    ) -> None:
        self.user_data_dir = os.path.expanduser(user_data_dir)
        self.headless = headless
        #: Optional storage-state JSON to seed the profile with on launch.
        self.storage_state = os.path.expanduser(storage_state) if storage_state else None
        #: Browser channel: the real installed Google Chrome by default,
        #: which does not trip bot detection the way bundled Chromium does.
        self.channel = channel
        self._playwright = None
        self.context: Optional[BrowserContext] = None

    async def start(self) -> BrowserContext:
        self._playwright = await async_playwright().start()
        launch_kwargs = dict(
            headless=self.headless,
            args=STEALTH_ARGS,
            ignore_default_args=["--enable-automation"],
        )
        if self.channel:
            try:
                self.context = await self._playwright.chromium.launch_persistent_context(
                    self.user_data_dir, channel=self.channel, **launch_kwargs
                )
            except Exception:
                # No Chrome/Edge installed for that channel: fall back to
                # Playwright's own Chromium, still without the automation flag.
                self.context = await self._playwright.chromium.launch_persistent_context(
                    self.user_data_dir, **launch_kwargs
                )
        else:
            self.context = await self._playwright.chromium.launch_persistent_context(
                self.user_data_dir, **launch_kwargs
            )
        await self.context.add_init_script(STEALTH_INIT_SCRIPT)
        if self.storage_state:
            await self._apply_storage_state()
        return self.context

    async def _apply_storage_state(self) -> None:
        """Seed the profile from a storage-state JSON.

        This Playwright build's ``launch_persistent_context`` takes no
        ``storage_state`` argument, so cookies are added directly and
        localStorage is replayed through an init script.
        """
        try:
            with open(self.storage_state, encoding="utf-8") as fh:  # type: ignore[arg-type]
                state = json.load(fh)
        except FileNotFoundError as exc:
            raise PawnstormError(f"storage state not found: {self.storage_state}") from exc
        except json.JSONDecodeError as exc:
            raise PawnstormError(
                f"storage state is not valid JSON: {self.storage_state} ({exc})"
            ) from exc

        cookies = state.get("cookies") or []
        if cookies:
            await self.context.add_cookies(cookies)  # type: ignore[union-attr]

        seeds = {}
        for origin in state.get("origins") or []:
            items = origin.get("localStorage") or []
            entry = {i.get("name"): i.get("value") for i in items if i.get("name")}
            if entry and origin.get("origin"):
                seeds[origin["origin"]] = entry
        if seeds:
            script = (
                "(() => { try { const seeds = "
                + json.dumps(seeds)
                + "; const hit = seeds[location.origin];"
                " if (hit) for (const k in hit) localStorage.setItem(k, hit[k]);"
                " } catch (e) {} })();"
            )
            await self.context.add_init_script(script)  # type: ignore[union-attr]

    async def save_session(self, path: str) -> None:
        """Write cookies/localStorage to a portable storage-state JSON."""
        if self.context is None:
            raise PawnstormError("browser is not running")
        await self.context.storage_state(path=os.path.expanduser(path))

    async def new_page(self) -> Page:
        if self.context is None:
            await self.start()
        return await self.context.new_page()

    async def close(self) -> None:
        if self.context is not None:
            await self.context.close()
            self.context = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    async def __aenter__(self) -> "BrowserManager":
        await self.start()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()
