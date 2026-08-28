"""
L1: Regex router — instant, zero LLM, zero model loading.

Returns an Intent on match, None to fall through to the next layer.
Slot values are raw strings; the Executor resolves them.
"""

import re
from v3.core.models import Intent


# Words that signal the user wants a multi-step action, not just "open <app>"
_MULTI_STEP_WORDS = {
    "go", "click", "button", "menu", "then", "under",
    "recent", "file", "find", "show", "select", "navigate",
    "open and", "and then", "after",
}


class RegexRouter:

    def route(self, normalized: str, original: str) -> Intent | None:
        """
        Try every pattern in order.  First match wins.
        `normalized`  — lowercased, alias-expanded text.
        `original`    — original casing (used to extract paths accurately).
        """
        for method in [
            self._copy_paste_region,
            self._copy_region,
            self._paste_into_app,
            self._open_app,
            self._close_app,
            self._type_text,
            self._press_key,
            self._click,
            self._scroll,
            self._screenshot,
            self._list_windows,
            self._list_files,
            self._find_python_files,
        ]:
            result = method(normalized, original)
            if result is not None:
                return result
        return None

    # ── Clipboard / region ────────────────────────────────────────────────────

    def _copy_paste_region(self, nl: str, orig: str) -> Intent | None:
        m = re.search(
            r"copy[\w\s]*(?:region|area|this)[\w\s,]*(?:and\s+)?paste\s+(?:it\s+)?into\s+(\w[\w\s]*)",
            nl,
        )
        if m:
            return Intent("COPY_PASTE_REGION", {"paste_to": m.group(1).strip()})
        return None

    def _copy_region(self, nl: str, orig: str) -> Intent | None:
        if re.search(r"copy[\w\s]*(?:region|area|this)", nl):
            return Intent("COPY_REGION", {})
        return None

    def _paste_into_app(self, nl: str, orig: str) -> Intent | None:
        m = re.search(r"paste\s+(?:it\s+)?into\s+(\w[\w\s]*)", nl)
        if m:
            return Intent("PASTE_INTO_APP", {"app": m.group(1).strip()})
        return None

    # ── App control ───────────────────────────────────────────────────────────

    def _open_app(self, nl: str, orig: str) -> Intent | None:
        m = re.search(r"^open\s+([\w][\w\s]{0,25})$", nl)
        if m:
            app = m.group(1).strip()
            if not any(w in app.split() for w in _MULTI_STEP_WORDS):
                return Intent("OPEN_APP", {"app": app})
        return None

    def _close_app(self, nl: str, orig: str) -> Intent | None:
        m = re.search(r"^(?:close|quit|exit|kill)\s+(.+)$", nl)
        if m:
            return Intent("CLOSE_APP", {"app": m.group(1).strip()})
        return None

    # ── Input ─────────────────────────────────────────────────────────────────

    def _type_text(self, nl: str, orig: str) -> Intent | None:
        m = re.search(r"^(?:type|write|enter)\s+(.+)$", nl)
        if m:
            return Intent("TYPE_TEXT", {"text": m.group(1).strip().strip("\"'")})
        return None

    def _press_key(self, nl: str, orig: str) -> Intent | None:
        m = re.search(r"^press\s+(.+)$", nl)
        if m:
            return Intent("PRESS_KEY", {"keys": m.group(1).strip()})
        return None

    def _click(self, nl: str, orig: str) -> Intent | None:
        m = re.search(r"^click\s+(?:on\s+)?(.+)$", nl)
        if m:
            return Intent("CLICK", {"target": m.group(1).strip().strip("\"'")})
        return None

    def _scroll(self, nl: str, orig: str) -> Intent | None:
        m = re.search(r"scroll\s+(up|down)(?:\s+(\d+))?", nl)
        if m:
            return Intent("SCROLL", {
                "direction": m.group(1),
                "clicks": int(m.group(2)) if m.group(2) else 5,
            })
        return None

    # ── Screen ────────────────────────────────────────────────────────────────

    def _screenshot(self, nl: str, orig: str) -> Intent | None:
        if re.search(r"screenshot|what(?:'s| is).*(?:on.{0,10}screen|showing)", nl):
            return Intent("SCREENSHOT", {})
        return None

    def _list_windows(self, nl: str, orig: str) -> Intent | None:
        if re.search(r"list.*window|what.*window|open.*app|which.*(?:program|app|window)", nl):
            return Intent("LIST_WINDOWS", {})
        return None

    # ── Files ─────────────────────────────────────────────────────────────────

    def _list_files(self, nl: str, orig: str) -> Intent | None:
        if re.search(
            r"(?:list|show|tell|display|what)\b.*\b(?:files?|folders?|contents?|inside)"
            r"|(?:files?|folders?)\b.*\bpresent",
            nl,
        ) and not re.search(r"python\s+files?", nl):
            return Intent("LIST_FILES", {"raw_location": nl})
        return None

    def _find_python_files(self, nl: str, orig: str) -> Intent | None:
        if re.search(
            r"find.*python\s+files?|list.*python\s+files?|python\s+files.*(?:error|import)",
            nl,
        ):
            check_errors = bool(re.search(r"error|import|syntax", nl))
            return Intent("FIND_PYTHON_FILES", {
                "raw_location": nl,
                "check_errors": check_errors,
            })
        return None
