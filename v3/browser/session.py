"""
Persistent Playwright browser session.
Keeps one Chromium window open and reuses it — logged-in state survives across calls
because the profile is stored in PLAYWRIGHT_USER_DATA_DIR (not a temp dir).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright, Page, BrowserContext as _BC
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False


def is_available() -> bool:
    return _AVAILABLE


class BrowserSession:
    """Single-window Playwright session backed by a persistent Chromium profile."""

    def __init__(self, user_data_dir: str, headless: bool = False):
        self._user_data_dir = user_data_dir
        self._headless = headless
        self._pw = None
        self._ctx = None
        self._page = None

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    def _ensure_open(self) -> None:
        if not _AVAILABLE:
            raise RuntimeError(
                "playwright not installed — run:\n"
                "  pip install playwright\n"
                "  playwright install chromium"
            )
        if self._pw is not None:
            return
        Path(self._user_data_dir).mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()

        # Persistent profiles can stay locked for a few seconds after Chromium exits.
        # Retry up to 3× with a short back-off before giving up.
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                self._ctx = self._pw.chromium.launch_persistent_context(
                    user_data_dir=self._user_data_dir,
                    headless=self._headless,
                    viewport={"width": 1280, "height": 800},
                )
                self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
                return
            except Exception as e:
                last_err = e
                time.sleep(2 ** attempt)   # 1s, 2s, 4s

        raise RuntimeError(f"Could not launch browser after 3 attempts: {last_err}")

    def get_page(self) -> "Page":
        try:
            self._ensure_open()
            if self._page.is_closed():
                self._page = self._ctx.new_page()
            return self._page
        except Exception:
            # Session is dead (browser closed externally, context crashed, etc.)
            # Tear everything down and start a fresh session.
            self._reset()
            self._ensure_open()
            return self._page

    def _reset(self) -> None:
        """Silently close any live handles and clear all references."""
        for obj, method in ((self._ctx, "close"), (self._pw, "stop")):
            if obj:
                try:
                    getattr(obj, method)()
                except Exception:
                    pass
        self._pw = self._ctx = self._page = None

    def close(self) -> None:
        self._reset()


# ── Module-level singleton ─────────────────────────────────────────────────────

_session: BrowserSession | None = None


def get_session() -> BrowserSession:
    global _session
    if _session is None:
        import v3.config as cfg
        _session = BrowserSession(cfg.PLAYWRIGHT_USER_DATA_DIR)
    return _session


def close_session() -> None:
    global _session
    if _session:
        _session.close()
        _session = None
