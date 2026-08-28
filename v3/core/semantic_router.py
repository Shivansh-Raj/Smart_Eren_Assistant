"""
L3: Semantic router — sentence-transformer embeddings.

This is the layer that handles true paraphrases:
  "tell me everything inside this directory" → LIST_FILES
  ...without any LLM inference.

Gracefully disabled if sentence-transformers is not installed.
Model (~80 MB) is downloaded once on first run, then cached locally.
"""

from __future__ import annotations
import numpy as np
from v3.core.models import Intent
from v3.intents.registry import REGISTRY

try:
    from sentence_transformers import SentenceTransformer
    _AVAILABLE = True
except ImportError:
    _AVAILABLE = False

import v3.config as config


class SemanticRouter:

    def __init__(self):
        if not _AVAILABLE:
            self._model = None
            self._embeddings = None
            return

        print(f"Loading semantic model ({config.SEMANTIC_MODEL})…", flush=True)
        self._model = SentenceTransformer(config.SEMANTIC_MODEL)
        self._intent_names: list[str] = []
        texts: list[str] = []

        for name, defn in REGISTRY.items():
            if defn.risk == "high":
                continue
            for example in defn.examples:
                self._intent_names.append(name)
                texts.append(example)

        self._embeddings = self._model.encode(texts, normalize_embeddings=True)
        print(f"Semantic router ready — {len(texts)} example embeddings.", flush=True)

    @property
    def available(self) -> bool:
        return _AVAILABLE and self._model is not None

    def route(self, normalized: str) -> Intent | None:
        if not self.available:
            return None

        query = self._model.encode([normalized], normalize_embeddings=True)[0]
        scores = self._embeddings @ query

        top_idx = np.argsort(scores)[::-1]
        top_score = float(scores[top_idx[0]])
        second_score = float(scores[top_idx[1]]) if len(top_idx) > 1 else 0.0

        margin = top_score - second_score
        if margin < config.SEMANTIC_MARGIN:
            return None  # ambiguous — abstain

        intent_name = self._intent_names[top_idx[0]]
        defn = REGISTRY[intent_name]

        if top_score < defn.sem_threshold:
            return None

        return Intent(
            name=intent_name,
            slots={},
            confidence=top_score,
            source="semantic",
        )
