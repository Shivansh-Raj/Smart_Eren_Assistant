"""
V3 agent — four-layer routing pipeline.

Layer 0: Normalization        (~0 ms)
Layer 1: Regex router         (~1 ms)   — structured commands, always-on
Layer 2: RapidFuzz router     (~5 ms)   — typos, near-duplicates
Layer 3: Semantic router      (~20 ms)  — paraphrases, meaning-level match
Layer 4: LLM router           (~2-5 s)  — small text-only classifier model
Planner: Full multi-step      (slow)    — plan-then-verify, ReAct fallback

Each layer tries to route the command; the first confident match wins.
"""

import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from v3.core.normalize import normalize
from v3.core.context import Context
from v3.core.location_resolver import LocationResolver
from v3.core.regex_router import RegexRouter
from v3.core.fuzzy_router import FuzzyRouter
from v3.core.semantic_router import SemanticRouter
from v3.core.llm_router import LLMRouter
from v3.core.executor import Executor
from v3.core.planner import Planner
import v3.config as config

# ── Singletons (created once per process) ────────────────────────────────────

_ctx      = Context()
_resolver = LocationResolver()
_executor = Executor(_resolver)
_regex    = RegexRouter()

# L2/L3 are lazy — only initialized if their packages are installed
_fuzzy:    FuzzyRouter    | None = None
_semantic: SemanticRouter | None = None
_llm_router: LLMRouter   | None = None
_planner:  Planner       | None = None


def _get_fuzzy() -> FuzzyRouter | None:
    global _fuzzy
    if _fuzzy is None and config.FUZZY_ENABLED:
        try:
            f = FuzzyRouter()
            _fuzzy = f if f.available else None
        except Exception:
            pass
    return _fuzzy


def _get_semantic() -> SemanticRouter | None:
    global _semantic
    if _semantic is None and config.SEMANTIC_ENABLED:
        try:
            s = SemanticRouter()
            _semantic = s if s.available else None
        except Exception:
            pass
    return _semantic


def _get_llm_router() -> LLMRouter:
    global _llm_router
    if _llm_router is None:
        _llm_router = LLMRouter(config.LLM_ROUTER_MODEL)
    return _llm_router


def _get_planner() -> Planner:
    global _planner
    if _planner is None:
        _planner = Planner(config.OLLAMA_MODEL, _executor)
    return _planner


# ── Main entry point ──────────────────────────────────────────────────────────

def run_task(
    task: str,
    on_step=None,
    on_plan=None,
    on_layer=None,
    on_validate=None,
    confirm_fn=None,
    ask_fn=None,
    region_fn=None,
) -> str:
    """
    on_step(step_num, tool, args, result)  — called after each plan step executes
    on_plan(steps: list[dict])             — called once when a plan is ready, before execution
    on_layer(layer: str, intent: str)      — called when a routing layer fires
    on_validate(achieved: bool)            — called after end-to-end goal verification
    """
    normalized = normalize(task)

    def _exec(intent, layer: str):
        if on_layer:
            on_layer(layer, intent.name)
        return _executor.execute(intent, _ctx, confirm_fn, ask_fn, region_fn, on_step)

    def _plan(label: str):
        if on_layer:
            on_layer(label, "COMPLEX")
        return _get_planner().execute(
            task, _ctx,
            on_step=on_step, on_plan=on_plan, on_validate=on_validate,
            confirm_fn=confirm_fn, ask_fn=ask_fn, region_fn=region_fn,
        )

    # L1: Regex — instant, always available
    intent = _regex.route(normalized, task)
    if intent:
        return _exec(intent, "L1")

    # L2: Fuzzy — catches typos, near-duplicates
    fuzzy = _get_fuzzy()
    if fuzzy:
        intent = fuzzy.route(normalized)
        if intent:
            return _exec(intent, "L2")

    # L3: Semantic — paraphrase understanding, no LLM
    semantic = _get_semantic()
    if semantic:
        intent = semantic.route(normalized)
        if intent:
            return _exec(intent, "L3")

    # Pre-L4 guard: "open X and [do something]" is always multi-step.
    # Small classifiers see "open brave" and fire OPEN_APP, dropping the rest of the command.
    # Catch this pattern before L4 has a chance to misclassify it.
    if re.match(r"^open\s+\w+\s+and\b", normalized):
        return _plan("Planner")

    # L4: Small LLM classifier (text-only, fast)
    router = _get_llm_router()
    intent = router.classify(normalized)
    if intent:
        if intent.name == "COMPLEX" or intent.slots.get("_complexity") == "complex":
            return _plan("L4→Planner")
        return _exec(intent, "L4")

    # Planner fallback — for genuinely complex or unrecognized tasks
    return _plan("Planner")
