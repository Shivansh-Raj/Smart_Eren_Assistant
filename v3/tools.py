"""
V3 unified tool dispatch — desktop tools (from v2) + browser tools (Playwright).

Import this instead of v2.tools whenever you need the full tool set.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from v2.tools import execute_tool as _v2_execute, TOOL_SCHEMAS as _V2_SCHEMAS
from v3.browser.tools import (
    tool_browser_open,
    tool_browser_navigate,
    tool_browser_find_element,
    tool_browser_click,
    tool_browser_type,
    tool_browser_extract_text,
    tool_browser_wait_for_load,
    tool_browser_screenshot,
    tool_browser_close,
)

# ── Browser tool schemas (visible to the planner) ─────────────────────────────

BROWSER_TOOL_SCHEMAS: list[dict] = [
    {
        "name": "browser_open",
        "description": (
            "Launch or reuse a persistent Chromium browser window (Playwright). "
            "Call this first for any web task. The same logged-in profile is reused across calls."
        ),
        "parameters": {},
    },
    {
        "name": "browser_navigate",
        "description": "Navigate the browser to a URL.",
        "parameters": {
            "url": "string — full URL or bare domain (https:// prefix added if missing)",
        },
    },
    {
        "name": "browser_find_element",
        "description": (
            "Find a browser element by its visible text, aria-label, or role. "
            "Uses DOM/accessibility tree first (fast, no screenshot). "
            "Falls back to OCR only when DOM lookup fails."
        ),
        "parameters": {
            "target": "string — element label, button text, link text, or ARIA role description",
        },
    },
    {
        "name": "browser_click",
        "description": "Click a browser element by its label/text, or by explicit x,y screen coordinates.",
        "parameters": {
            "target": "string — label or visible text of the element to click (uses DOM/AX resolution)",
            "x": "integer — pixel X for coord-click (optional, use when you have coords from find_element)",
            "y": "integer — pixel Y for coord-click (optional)",
        },
    },
    {
        "name": "browser_type",
        "description": "Type text into the focused or specified browser input field.",
        "parameters": {
            "text": "string — text to type",
            "target": "string — input field to focus first (optional; leave blank to type into current focus)",
            "press_enter": "boolean — press Enter after typing (default false)",
        },
    },
    {
        "name": "browser_extract_text",
        "description": "Extract visible text from a browser element or the whole page.",
        "parameters": {
            "target": "string — label/text of the element to read (optional; empty = whole visible page text)",
        },
    },
    {
        "name": "browser_wait_for_load",
        "description": "Wait for the page to finish loading after navigation or a click that triggers a page change.",
        "parameters": {
            "timeout": "integer — max milliseconds to wait (default 10000)",
        },
    },
    {
        "name": "browser_screenshot",
        "description": (
            "Take a screenshot of the browser viewport and run OCR on it. "
            "Use this only as a last resort when browser_find_element cannot locate an element."
        ),
        "parameters": {},
    },
    {
        "name": "browser_close",
        "description": "Close the Playwright browser session.",
        "parameters": {},
    },
]

ALL_TOOL_SCHEMAS: list[dict] = _V2_SCHEMAS + BROWSER_TOOL_SCHEMAS

# ── Dispatch registry ──────────────────────────────────────────────────────────

_BROWSER_REGISTRY: dict[str, callable] = {
    "browser_open":          tool_browser_open,
    "browser_navigate":      tool_browser_navigate,
    "browser_find_element":  tool_browser_find_element,
    "browser_click":         tool_browser_click,
    "browser_type":          tool_browser_type,
    "browser_extract_text":  tool_browser_extract_text,
    "browser_wait_for_load": tool_browser_wait_for_load,
    "browser_screenshot":    tool_browser_screenshot,
    "browser_close":         tool_browser_close,
}


def execute_tool(
    name: str,
    args: dict,
    confirm_fn=None,
    ask_fn=None,
    region_fn=None,
) -> dict:
    """Route to browser tool or v2 desktop tool."""
    if name in _BROWSER_REGISTRY:
        try:
            return _BROWSER_REGISTRY[name](args)
        except Exception as e:
            return {"success": False, "error": str(e)}
    return _v2_execute(name, args, confirm_fn=confirm_fn, ask_fn=ask_fn, region_fn=region_fn)
