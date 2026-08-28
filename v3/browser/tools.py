"""
Browser tools backed by Playwright.

Resolution priority (matches the architecture doc):
  1. DOM / accessibility tree  (role, aria-label, placeholder, visible text)
  2. OCR on browser screenshot  (fallback for icon-only elements)

Never screenshot the browser speculatively — only when DOM resolution fails.
The session is a module-level singleton so the browser window stays open.
"""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from v3.browser.session import get_session, is_available


# ── Helpers ────────────────────────────────────────────────────────────────────

def _page():
    return get_session().get_page()


def _find_by_dom(page, target: str):
    """Try DOM/AX strategies in order. Returns (locator, strategy_name) or (None, None)."""
    t = target.strip()
    strategies = [
        ("aria-label-exact",  lambda: page.locator(f"[aria-label='{t}']").first),
        ("aria-label-partial", lambda: page.locator(f"[aria-label*='{t}']").first),
        ("placeholder",        lambda: page.locator(f"[placeholder*='{t}']").first),
        ("role=button",        lambda: page.get_by_role("button", name=t).first),
        ("role=link",          lambda: page.get_by_role("link", name=t).first),
        ("role=textbox",       lambda: page.get_by_role("textbox", name=t).first),
        ("role=searchbox",     lambda: page.get_by_role("searchbox", name=t).first),
        ("role=combobox",      lambda: page.get_by_role("combobox", name=t).first),
        ("role=menuitem",      lambda: page.get_by_role("menuitem", name=t).first),
        ("text",               lambda: page.get_by_text(t, exact=False).first),
        ("title",              lambda: page.locator(f"[title*='{t}']").first),
        ("name-attr",          lambda: page.locator(f"[name*='{t}']").first),
    ]
    for name, fn in strategies:
        try:
            loc = fn()
            if loc.is_visible(timeout=800):
                return loc, name
        except Exception:
            continue
    return None, None


def _find_by_ocr(page, target: str) -> dict:
    """OCR the browser viewport and search for the target text."""
    try:
        from PIL import Image
        screenshot_bytes = page.screenshot()
        img = Image.open(io.BytesIO(screenshot_bytes))

        # Try to import easyocr or fall back to pytesseract for word boxes
        try:
            import sys as _sys, os as _os
            _sys.path.insert(0, str(Path(__file__).parent.parent.parent))
            from actions import ocr_engine
            words = ocr_engine.extract_word_boxes(img, min_confidence=30)
            target_lower = target.lower()
            for w in words:
                if target_lower in w.get("text", "").lower():
                    return {
                        "success": True,
                        "found": True,
                        "x": w["left"] + w["width"] // 2,
                        "y": w["top"] + w["height"] // 2,
                        "strategy": "ocr",
                    }
        except Exception:
            pass

        return {"success": False, "found": False, "error": f"'{target}' not found in DOM or OCR"}
    except Exception as e:
        return {"success": False, "found": False, "error": f"OCR fallback failed: {e}"}


def _check_available() -> dict | None:
    if not is_available():
        return {"success": False, "error": (
            "playwright not installed.\n"
            "Run:  pip install playwright && playwright install chromium"
        )}
    return None


# ── Tool implementations ────────────────────────────────────────────────────────

def tool_browser_open(args: dict) -> dict:
    """Launch or reuse the persistent Chromium session."""
    err = _check_available()
    if err:
        return err
    try:
        page = _page()
        return {"success": True, "url": page.url, "title": page.title()}
    except Exception as e:
        return {"success": False, "error": str(e)}


def tool_browser_navigate(args: dict) -> dict:
    """Navigate to a URL."""
    err = _check_available()
    if err:
        return err
    url = args.get("url", "").strip()
    if not url:
        return {"success": False, "error": "No URL provided"}
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    try:
        page = _page()
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        return {"success": True, "url": page.url, "title": page.title()}
    except Exception as e:
        return {"success": False, "error": str(e)}


def tool_browser_find_element(args: dict) -> dict:
    """Find an element by text/label. DOM first, OCR fallback."""
    err = _check_available()
    if err:
        return err
    target = args.get("target", "").strip()
    if not target:
        return {"success": False, "error": "No target specified"}
    try:
        page = _page()
        loc, strategy = _find_by_dom(page, target)
        if loc:
            box = loc.bounding_box()
            return {
                "success": True,
                "found": True,
                "x": int(box["x"] + box["width"] / 2),
                "y": int(box["y"] + box["height"] / 2),
                "strategy": strategy,
            }
        return _find_by_ocr(page, target)
    except Exception as e:
        return {"success": False, "found": False, "error": str(e)}


def tool_browser_click(args: dict) -> dict:
    """Click a browser element by target text/label, or by explicit x,y coordinates."""
    err = _check_available()
    if err:
        return err
    target = args.get("target", "").strip()
    x = args.get("x")
    y = args.get("y")
    try:
        page = _page()
        if x is not None and y is not None:
            page.mouse.click(float(x), float(y))
            return {"success": True, "strategy": "coords"}
        if target:
            loc, strategy = _find_by_dom(page, target)
            if loc:
                loc.click()
                return {"success": True, "clicked": target, "strategy": strategy}
            found = _find_by_ocr(page, target)
            if found.get("found"):
                page.mouse.click(found["x"], found["y"])
                return {"success": True, "clicked": target, "strategy": "ocr"}
        return {"success": False, "error": f"Could not find '{target}'"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def tool_browser_type(args: dict) -> dict:
    """Type text into the focused or specified browser input."""
    err = _check_available()
    if err:
        return err
    text = args.get("text", "")
    target = args.get("target", "").strip()
    press_enter = bool(args.get("press_enter", False))
    try:
        page = _page()
        if target:
            loc, _ = _find_by_dom(page, target)
            if loc:
                loc.click()
                loc.fill("")
            else:
                found = _find_by_ocr(page, target)
                if found.get("found"):
                    page.mouse.click(found["x"], found["y"])
        page.keyboard.type(str(text), delay=20)
        if press_enter:
            page.keyboard.press("Enter")
        return {"success": True, "typed": text}
    except Exception as e:
        return {"success": False, "error": str(e)}


import re as _re

# Price / numeric value patterns — tried before generic text search
_PRICE_RE = _re.compile(
    r'(?<!\w)'                            # not preceded by a word char
    r'(?:'
    r'\$[\d,]+\.?\d*'                     # $875.20  $1,200
    r'|'
    r'[\d,]+\.\d{2}\s*(?:USD|EUR|GBP|INR)\b'  # 875.20 USD
    r'|'
    r'(?:Rs\.?|₹)\s*[\d,]+'             # Rs. 72,000  ₹72000
    r')'
    r'(?!\w)'
)

_PRICE_KEYWORDS = frozenset({
    'price', 'cost', 'rate', 'stock', 'value', 'amount', 'total',
    'fee', 'charge', 'quote', 'bid', 'ask', 'market cap', 'revenue',
})


def _is_price_target(target: str) -> bool:
    t = target.lower()
    return any(kw in t for kw in _PRICE_KEYWORDS)


def _find_price_in_page(full_text: str) -> str:
    """Return the first price-like token found anywhere on the page."""
    m = _PRICE_RE.search(full_text)
    return m.group().strip() if m else ""


def tool_browser_extract_text(args: dict) -> dict:
    """
    Extract text from a browser element or the whole visible page.

    When copy_to_clipboard=True (the default):
      - copies the found text to clipboard, ready for ctrl+v
      - returns success=False if no meaningful text could be found, so
        the plan verifier can catch the failure instead of silently pasting nothing
    """
    err = _check_available()
    if err:
        return err
    target = args.get("target", "").strip()
    copy_cb = args.get("copy_to_clipboard", True)
    try:
        page = _page()

        # Wait for any pending navigation / JS rendering to settle.
        # Google's stock price widget is JS-rendered — without this wait, we may
        # scrape the page before the price element exists in the DOM.
        try:
            page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass  # JS-heavy SPAs often never reach networkidle; proceed anyway
        text = ""

        # ── 1. DOM / accessibility tree ──────────────────────────────────────
        if target:
            loc, _ = _find_by_dom(page, target)
            if loc:
                content = loc.text_content() or ""
                try:
                    content = content or loc.input_value()
                except Exception:
                    pass
                content = content.strip()
                if content:
                    # For price targets, only trust the DOM text if it actually
                    # looks like a price.  Elements like "nvidia price today" or
                    # "Search: nvidia price" are labels, not values — skip them.
                    if _is_price_target(target) and not _PRICE_RE.search(content):
                        pass   # discard label; fall through to page-level extraction
                    else:
                        text = content

        # ── 2. Full page innerText ────────────────────────────────────────────
        if not text:
            full = page.evaluate("() => document.body.innerText") or ""

            # 2a. Price targets: scan for the first $NNN.NN / NNN.NN USD token.
            #     This finds "$875.20" instead of "nvidia price" from the search bar.
            if target and _is_price_target(target):
                text = _find_price_in_page(full)

            # 2b. General keyword match — prefer shorter lines (values over sentences).
            if not text and target:
                t_low = target.lower()
                candidates = [
                    l.strip() for l in full.split("\n")
                    if t_low in l.lower() and l.strip() and len(l.strip()) < 120
                ]
                if candidates:
                    text = min(candidates, key=len)

            # 2c. No target — return first block of meaningful text.
            if not text and not target:
                meaningful = [l.strip() for l in full.split("\n") if len(l.strip()) > 4]
                text = "\n".join(meaningful[:20])

        # ── 3. Guard: reject text that IS the search query ────────────────────
        # If we asked for "price" and got back "nvidia price" it means we found
        # the search bar, not the value.  Treat this as a failure.
        if target and text and text.lower() == target.lower():
            text = ""
        # Also reject if the extracted text contains the full goal string
        # (symptom that we scraped the wrong element)
        if text and len(text) > 80:
            text = ""   # too long to be a price / value — likely a paragraph

        # ── 4. Clipboard ──────────────────────────────────────────────────────
        if text:
            if copy_cb:
                try:
                    import pyperclip
                    pyperclip.copy(text)
                except Exception:
                    pass
            return {"success": True, "text": text, "copied_to_clipboard": copy_cb}

        # Nothing useful found
        if copy_cb:
            # Return failure so the plan verifier knows to replan
            return {
                "success": False,
                "error": (
                    f"Could not extract a value for '{target}' from the page. "
                    "The content may still be loading or the element is dynamically rendered. "
                    "Try browser_screenshot to see the current state."
                ),
                "text": "",
            }
        return {"success": True, "text": "", "copied_to_clipboard": False}
    except Exception as e:
        return {"success": False, "error": str(e)}


def tool_browser_wait_for_load(args: dict) -> dict:
    """Wait for the page to finish loading (networkidle, with graceful timeout)."""
    err = _check_available()
    if err:
        return err
    timeout = int(args.get("timeout", 10000))
    try:
        page = _page()
        try:
            page.wait_for_load_state("networkidle", timeout=timeout)
        except Exception:
            pass  # JS-heavy SPAs often never reach networkidle — that's fine
        return {"success": True, "url": page.url, "title": page.title()}
    except Exception as e:
        return {"success": False, "error": str(e)}


def tool_browser_screenshot(args: dict) -> dict:
    """
    Browser viewport screenshot with OCR.
    Use only as a fallback when DOM resolution fails — prefer find_element first.
    """
    err = _check_available()
    if err:
        return err
    try:
        page = _page()
        screenshot_bytes = page.screenshot()
        b64 = base64.b64encode(screenshot_bytes).decode()

        ocr_text = ""
        try:
            from PIL import Image
            import sys as _sys
            _sys.path.insert(0, str(Path(__file__).parent.parent.parent))
            from actions import ocr_engine
            img = Image.open(io.BytesIO(screenshot_bytes))
            ocr_text = ocr_engine.extract_text(img)
        except Exception:
            pass

        return {"success": True, "_image_b64": b64, "ocr_text": ocr_text, "url": page.url}
    except Exception as e:
        return {"success": False, "error": str(e)}


def tool_browser_close(args: dict) -> dict:
    """Close the Playwright browser session."""
    try:
        from v3.browser.session import close_session
        close_session()
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}
