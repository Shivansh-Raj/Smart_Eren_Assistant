from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class Intent:
    name: str
    slots: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    source: Literal["regex", "fuzzy", "semantic", "llm"] = "regex"


@dataclass
class PlanStep:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    expect: str = ""
    needs_verify: bool = False


@dataclass
class Plan:
    goal: str
    steps: list[PlanStep] = field(default_factory=list)
