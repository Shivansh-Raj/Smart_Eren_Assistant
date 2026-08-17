"""
Turns raw natural-language text into a list of structured Intent objects.

Design note for future extension:
This is deliberately rule-based (regex/keyword matching) for v1 — it's fast,
free, fully offline, and transparent to debug. To upgrade later to a local
LLM (e.g. via Ollama), keep the SAME output contract: a list of Intent
objects with `type` and `params`. Only this file changes; core/orchestrator.py
and all skills stay identical. That's the whole point of the split.

Compound commands ("click Next and copy the text into Notepad") are split
into clauses on connector words and parsed independently, left to right,
sharing one SessionContext so later clauses can omit details already implied
("copy from the next page" doesn't need to repeat "into Notepad").
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

# --- Intent type constants -------------------------------------------------
COPY_REGION_TO_APP = "copy_region_to_app"   # capture region -> OCR -> paste into app
COPY_REGION = "copy_region"                  # capture region -> OCR -> clipboard only
PASTE_TO_APP = "paste_to_app"                # paste current clipboard into app
OPEN_APP = "open_app"                        # launch an application
CLICK_TEXT = "click_text"                    # click a UI element by its visible text
UNKNOWN = "unknown"

CONNECTORS = re.compile(r"\s+(?:and then|then|and)\s+", re.IGNORECASE)


@dataclass
class Intent:
    type: str
    params: Dict[str, Any] = field(default_factory=dict)
    raw: str = ""


def _extract_app_name(clause: str) -> Optional[str]:
    """Pull an app name out of phrases like 'into notepad' / 'in word' / 'to chrome'."""
    m = re.search(r"\b(?:into|in|to)\s+([a-zA-Z][\w\s]{0,30}?)(?:$|[.,]|\band\b)", clause, re.IGNORECASE)
    if m:
        return m.group(1).strip().lower()
    return None


def _extract_click_target(clause: str) -> Optional[str]:
    """Pull the label to click from 'click on Next' / 'click "Submit"' etc."""
    m = re.search(r'click(?:\s+on)?\s+["\']?([^"\'.,]+)["\']?', clause, re.IGNORECASE)
    if m:
        target = m.group(1).strip()
        # strip leading articles that are never part of a UI label
        target = re.sub(r'^(?:the|a|an)\s+', '', target, flags=re.IGNORECASE).strip()
        return target if target else None
    return None


def _parse_clause(clause: str) -> Intent:
    text = clause.strip()
    low = text.lower()

    has_copy = "copy" in low
    has_paste = "paste" in low
    has_click = "click" in low
    has_open = low.startswith("open") or " open " in low

    if has_click:
        target = _extract_click_target(text)
        if target:
            return Intent(CLICK_TEXT, {"target": target}, text)

    if has_open:
        m = re.search(r"\bopen\s+([a-zA-Z][\w\s]{0,30})", text, re.IGNORECASE)
        if m:
            return Intent(OPEN_APP, {"app": m.group(1).strip().lower()}, text)

    if has_copy and has_paste:
        app = _extract_app_name(text)
        return Intent(COPY_REGION_TO_APP, {"app": app}, text)

    if has_copy:
        return Intent(COPY_REGION, {}, text)

    if has_paste and not has_copy:
        app = _extract_app_name(text)
        return Intent(PASTE_TO_APP, {"app": app}, text)

    return Intent(UNKNOWN, {}, text)


def parse(command: str) -> List[Intent]:
    """Split a (possibly compound) command into an ordered list of Intents."""
    clauses = [c for c in CONNECTORS.split(command) if c.strip()]
    if not clauses:
        return [Intent(UNKNOWN, {}, command)]
    return [_parse_clause(c) for c in clauses]