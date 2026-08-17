"""
Tracks every tool call made during a task so the agent knows what it has
already tried and can avoid repeating failed actions.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ActionRecord:
    step:    int
    tool:    str
    args:    dict
    summary: str   # truncated result
    success: bool


class ActionHistory:
    def __init__(self):
        self._records: list[ActionRecord] = []
        self._step = 0

    def add(self, tool: str, args: dict, result: Any, success: bool = True):
        self._step += 1
        text = str(result)
        summary = text[:120] + "…" if len(text) > 120 else text
        self._records.append(ActionRecord(self._step, tool, args, summary, success))

    def already_failed(self, tool: str, args: dict) -> bool:
        """True if this exact tool+args combo previously failed."""
        for r in self._records:
            if r.tool == tool and r.args == args and not r.success:
                return True
        return False

    def last_n(self, n: int = 6) -> list[ActionRecord]:
        return self._records[-n:]

    def summary(self, n: int = 8) -> str:
        if not self._records:
            return "No actions taken yet."
        lines = []
        for r in self.last_n(n):
            icon = "✓" if r.success else "✗"
            args_str = str(r.args)[:70]
            lines.append(f"  {r.step}. [{icon}] {r.tool}({args_str}) → {r.summary}")
        return "\n".join(lines)
