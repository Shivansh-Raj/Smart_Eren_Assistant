"""
L2: RapidFuzz router — catches typos and near-duplicates that regex misses.
("open chrom", "list file in project", etc.)

Never auto-executes high-risk intents — those need regex certainty or explicit confirmation.
Gracefully disabled if rapidfuzz is not installed.
"""

from v3.core.models import Intent
from v3.intents.registry import REGISTRY, IntentDef

try:
    from rapidfuzz import fuzz, process as rfprocess
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False


class FuzzyRouter:

    def __init__(self):
        if not _AVAILABLE:
            self._examples: list[tuple[str, str]] = []
            return

        # Build flat list of (example_text, intent_name)
        self._examples: list[tuple[str, str]] = []
        for name, defn in REGISTRY.items():
            if defn.risk == "high":
                continue  # never fuzzy-match high-risk intents
            for example in defn.examples:
                self._examples.append((example, name))

    @property
    def available(self) -> bool:
        return _AVAILABLE

    def route(self, normalized: str) -> Intent | None:
        if not _AVAILABLE or not self._examples:
            return None

        choices = [e[0] for e in self._examples]
        result = rfprocess.extractOne(
            normalized, choices, scorer=fuzz.token_set_ratio
        )
        if not result:
            return None

        best_text, score, idx = result
        intent_name = self._examples[idx][1]
        defn = REGISTRY[intent_name]

        if defn.risk == "high":
            return None

        if score < defn.fuzzy_threshold:
            return None

        # Check second-best score for ambiguity
        all_scores = rfprocess.extract(
            normalized, choices, scorer=fuzz.token_set_ratio, limit=3
        )
        if len(all_scores) >= 2:
            margin = all_scores[0][1] - all_scores[1][1]
            if margin < 5:
                return None  # too close to call

        return Intent(
            name=intent_name,
            slots={},
            confidence=score / 100.0,
            source="fuzzy",
        )
