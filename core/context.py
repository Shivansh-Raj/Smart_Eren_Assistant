"""
Tracks state across commands so follow-ups like "click Next and copy from
the next page" can resolve "the next page" / omitted app names / etc.

This is intentionally a plain object, not a database — v1 is single-session,
in-memory. Swap this for persistent storage later if needed.
"""

from dataclasses import dataclass, field
from typing import Optional, Tuple, List, Dict, Any


@dataclass
class SessionContext:
    last_app: Optional[str] = None          # e.g. "notepad"
    last_region: Optional[Tuple[int, int, int, int]] = None  # (x1,y1,x2,y2) on screen
    last_text: Optional[str] = None         # last OCR'd text
    last_click_target: Optional[str] = None # last text label clicked
    history: List[Dict[str, Any]] = field(default_factory=list)

    def record(self, intent_type: str, params: dict, result: Any = None):
        self.history.append({"intent": intent_type, "params": params, "result": result})

    def resolve_app(self, explicit_app: Optional[str]) -> Optional[str]:
        """If a command doesn't name an app, fall back to the last one used."""
        return explicit_app or self.last_app