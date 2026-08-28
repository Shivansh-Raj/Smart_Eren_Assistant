"""
L4: LLM intent classifier — small, fast, text-only Ollama model.

Only reached when L1-L3 all fail or abstain.  This is classification only —
the big vision model (Tier 2 / Planner) is NOT called here.

Validated intent names come from the registry allow-list; anything else is rejected.
If complexity == "complex", the result routes to the Planner instead of Executor.
"""

import json
import re
import ollama

from v3.core.models import Intent
from v3.intents.registry import REGISTRY
import v3.config as config

_VALID_INTENTS = set(REGISTRY.keys()) | {"COMPLEX", "UNKNOWN"}

_INTENT_LIST = ", ".join(sorted(REGISTRY.keys()))

SYSTEM = f"""You are an intent classifier for a desktop automation agent on Windows.

Given a user command, respond with JSON only:
{{"intent": "INTENT_NAME", "slots": {{"key": "value"}}, "complexity": "simple"}}

Valid intents: {_INTENT_LIST}, COMPLEX, UNKNOWN

Rules:
- OPEN_APP: ONLY when the user wants to open a single app and nothing else. "open notepad" → OPEN_APP.
- COMPLEX: any command that involves TWO OR MORE actions, a sequence, or a browser task:
    "open brave and search for X"         → COMPLEX  (open + search = two actions)
    "open youtube and play something"     → COMPLEX
    "search for X on google"              → COMPLEX
    "go to gmail and check emails"        → COMPLEX
    "open notepad and type hello"         → COMPLEX
    "open chrome and paste into notepad"  → COMPLEX
- UNKNOWN: command makes no sense as a desktop action.
- For simple single-action commands pick the specific intent.
- Extract slots (e.g. "app": "chrome", "location": "my project").
- complexity is "complex" only for COMPLEX intent.
- JSON only — no explanation."""


class LLMRouter:

    def __init__(self, model: str):
        self._model = model
        self._available: bool | None = None  # None = untested

    def _check_model(self) -> bool:
        if self._available is not None:
            return self._available
        try:
            models = ollama.list()
            names = [m.model.split(":")[0] for m in models.models]
            primary = self._model.split(":")[0]
            self._available = primary in names
        except Exception:
            self._available = False
        return self._available

    def classify(self, normalized: str) -> Intent | None:
        model = self._model
        if not self._check_model():
            # Fall back to the main vision model — slower but available
            model = config.OLLAMA_MODEL

        try:
            resp = ollama.chat(
                model=model,
                messages=[
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": normalized},
                ],
                format="json",
                options={"temperature": 0.0, "num_predict": 150},
            )
        except Exception:
            return None

        raw = resp["message"]["content"].strip()
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()

        try:
            data = json.loads(clean)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", clean, re.DOTALL)
            try:
                data = json.loads(m.group()) if m else {}
            except Exception:
                return None

        intent_name = str(data.get("intent", "")).strip().upper()
        if intent_name not in _VALID_INTENTS or intent_name == "UNKNOWN":
            return None

        slots = data.get("slots") or {}
        # Carry complexity signal on the COMPLEX intent
        if intent_name == "COMPLEX" or data.get("complexity") == "complex":
            slots["_complexity"] = "complex"

        return Intent(
            name=intent_name,
            slots=slots,
            confidence=0.88,
            source="llm",
        )
