# Local Desktop Agent — V3 Architecture (Final)

**Constraint carried over from V1/V2, non-negotiable: fully local, fully free. No cloud APIs, no paid inference, no data leaving the machine.** This rules out Groq or any hosted-model layer. Everywhere the community/AI-suggested design called for Groq, this version substitutes a small local model via Ollama instead.

## Why change anything

V2's problem isn't Tier 1 or Tier 2 individually — it's the gap between them:

```
Regex matched   → instant
Regex failed    → full vision/LLM ReAct loop (30–60s)
```

There is nothing in between. A paraphrase like *"tell me everything inside this folder"* fails the regex and falls all the way into the expensive agent loop, even though it's a trivially simple command. V3 fixes this by inserting two cheap layers before the LLM is ever touched, and by splitting Tier 2 internally so it stops re-invoking the LLM after every single step.

## Pipeline overview

```
                        USER INPUT
                            │
                            ▼
                  ┌───────────────────┐
                  │ NORMALIZE         │  lowercase, alias expansion, cleanup
                  └─────────┬─────────┘
                            │
                            ▼
                  ┌───────────────────┐
                  │ L1: REGEX         │  ~<1ms — existing Tier 1 patterns
                  └─────────┬─────────┘
                   match?───┼── yes ──► EXECUTE
                            │ no
                            ▼
                  ┌───────────────────┐
                  │ L2: RAPIDFUZZ     │  ~few ms — typos, near-duplicates
                  └─────────┬─────────┘
                  confident?┼── yes ──► EXECUTE
                            │ no
                            ▼
                  ┌───────────────────┐
                  │ L3: SEMANTIC      │  local sentence-transformer embeddings
                  │     ROUTER        │  — paraphrases, meaning-level match
                  └─────────┬─────────┘
                  confident?┼── yes ──► EXECUTE
                            │ no
                            ▼
                  ┌───────────────────┐
                  │ L4: LOCAL LLM     │  small Ollama model, JSON-schema
                  │     INTENT PARSER │  constrained classification only
                  └─────────┬─────────┘
                    simple? │ complex?
                  ┌─────────┴──────────┐
                  ▼                    ▼
             EXECUTOR              PLANNER → EXECUTOR (loop, verify-on-deviation)
```

Everything through L3 is deterministic, local, and effectively instant. L4 is the only place an LLM is invoked, and even then only for classification — the heavy vision/ReAct loop is reserved for genuinely complex, multi-step goals.

---

## Layer 0: Normalization

Cheap text cleanup before any routing — lowercase, whitespace collapse, alias expansion (`"vs code"` → `"vscode"`, `"folder"` → `"directory"`). Improves hit rate at every downstream layer. Keep the replacement list small and boring; this is not the place for cleverness.

## Layer 1: Regex (existing Tier 1, unchanged)

Keep exactly what V2 already does for structured commands (`open chrome`, `press ctrl+s`, `scroll down 3`). It's free and it works. The only change: instead of returning ad-hoc strings/dicts, every layer emits the same shape:

```python
@dataclass
class Intent:
    name: str
    slots: dict[str, Any]
    confidence: float
    source: str   # "regex" | "fuzzy" | "semantic" | "llm"
```

This unifies what downstream code (executor, history, logging) has to deal with.

## Layer 2: RapidFuzz (new)

Use **RapidFuzz**, not FuzzyWuzzy — same API shape, meaningfully faster, actively maintained. Purpose: catch typos and near-duplicates that regex misses (`"open chrom"`, `"list file in project"`). Not meant to handle real paraphrases — that's L3's job.

Maintain an `INTENT_EXAMPLES` map (canonical phrasings per intent) and score against it with `fuzz.token_set_ratio`. Use **risk-weighted thresholds**, not a single global cutoff:

| Risk level | Auto-execute threshold |
|---|---|
| Low (list files, screenshot) | ≥ 85 |
| Medium (open/close app) | ≥ 90 |
| High (delete, overwrite) | Don't use fuzzy match at all — require regex or explicit confirmation |

Never let a fuzzy match trigger a destructive action on its own.

## Layer 3: Semantic router (new — the actual gap being filled)

A small local **sentence-transformer** (e.g. `all-MiniLM-L6-v2`, ~80MB, CPU-friendly) embeds a curated set of example phrasings per intent once at startup. At runtime, embed the incoming command, cosine-similarity against all intent examples, take the best match.

This is the layer that actually solves paraphrase understanding — *"tell me what's inside this folder"* → `LIST_FILES` — without ever calling an LLM. Fully offline, no API, runs in milliseconds on CPU after the model is loaded.

**Ambiguity margin check** (important, easy to skip): don't just take the top score — check the gap to the second-best.

```python
margin = top_score - second_score
if margin < 0.05:
    # too close to call — don't guess
    ask_user_to_disambiguate()
```

A 0.81 top score means nothing if the runner-up is 0.79.

## Layer 4: Local LLM intent classification (replaces the Groq proposal)

Only reached when L1–L3 all fail or land below threshold. Use a **small, fast local model via Ollama** — `phi3:mini`, `llama3.2:1b`/`3b`, or `qwen2.5:1.5b` are all good fits — not the 7B vision model you use for Tier 2's agent loop. This is text-only classification, so it should run in low single-digit seconds on CPU, not 30–60s.

Prompt constrains output to strict JSON:

```json
{
  "intent": "LIST_FILES",
  "slots": {"location": "my folder"},
  "complexity": "simple"
}
```

Validate `intent` against an allow-list before doing anything with it — never trust raw model output as an executable command. If `complexity: "simple"` → route straight to the executor. If `"complex"` → hand off to the planner.

This preserves the fully-offline guarantee. It will be slower than a hosted API, but it's a single short classification call, not the full vision ReAct loop — a large improvement over today's behavior where *any* regex miss falls straight into the expensive path.

## Location Resolver (unchanged concept, formalized)

Centralize path resolution so nothing downstream — especially the LLM — ever invents a filesystem path:

```
"my folder" → known alias? → context.last_directory? → ask user
```

`LOCATION_ALIASES` in config, `context.last_directory` for pronoun-style follow-ups, and an explicit disambiguation prompt (`ask_user`) as the fallback. The LLM should only ever see resolved paths, never produce them.

## Planner / Executor split for Tier 2 (structural fix, not a rework)

Current V2 loop re-invokes the LLM after *every* action:

```
OCR → LLM → tool → OCR → LLM → tool → ...
```

V3 change: for complex multi-step goals, get **one plan upfront**, execute deterministically, and only re-invoke the LLM when actual state diverges from expected state.

```
GOAL → PLANNER (one LLM call) → [step 1, step 2, step 3, ...]
         → EXECUTOR runs steps deterministically
         → re-plan only if verification fails
```

Also: don't OCR after every single action unconditionally. Tag each tool with whether its outcome needs visual confirmation (`type_text` usually doesn't; `click "Submit"` does) and only re-observe when necessary. This cuts both LLM calls and prompt size substantially for anything beyond 2-3 steps.

## Safety / confidence gating (formalized, extends V2's existing gates)

```python
result = router.route(command)

if result.confidence >= threshold_for(result.name):
    execute(result)
elif result.confidence >= lower_bound:
    verify_or_ask_user(result)
else:
    escalate_to_llm(command)
```

Thresholds are per-intent risk level (see L2 table above), not global. High-risk intents (delete, overwrite, run arbitrary terminal commands) always require either regex-level certainty or explicit user confirmation — never fuzzy or semantic match alone.

## Evaluation dataset (do this before writing more routing code)

Build `evaluation/commands.json` — 200–500 labeled commands spanning exact phrasings, paraphrases, typos, voice-transcription errors, ambiguous inputs, multi-step goals, and things that *should* be rejected. Track per-layer hit rate and accuracy:

```
Regex routing:      52%
Fuzzy routing:      10%
Semantic routing:   25%
LLM routing:         9%
Full agent/planner:  4%

Intent accuracy:    96%
Avg routing latency: <50ms (L1–L3), ~2-5s (L4)
```

Without this, there's no way to tell whether adding a layer actually helped or just introduced new false positives — especially true for the fuzzy and semantic layers, which are the two most likely to silently misfire.

## Proposed structure

```
v3/
├── main.py
├── core/
│   ├── models.py            # Intent dataclass
│   ├── normalize.py
│   ├── regex_router.py      # existing Tier 1 patterns
│   ├── fuzzy_router.py      # RapidFuzz
│   ├── semantic_router.py   # sentence-transformers
│   ├── llm_router.py        # local Ollama, classification only
│   ├── location_resolver.py
│   ├── context.py
│   ├── executor.py
│   ├── planner.py           # Tier 2, plan-then-verify
│   └── verifier.py
├── intents/
│   └── registry.py          # single source: examples, risk, executor mapping
├── actions/                 # unchanged from V2
├── models/
│   └── embeddings/          # local sentence-transformer weights
└── evaluation/
    ├── commands.json
    └── benchmarks.py
```

## Build order

1. **Phase 1 — stop easy commands from reaching the agent.** Unified `Intent` object, normalization, intent registry, location resolver, RapidFuzz layer. Biggest immediate win, smallest risk.
2. **Phase 2 — semantic router.** Sentence-transformer + confidence/margin logic. This is what actually solves paraphrasing.
3. **Phase 3 — local LLM classification layer.** Small Ollama model, JSON-schema-constrained, allow-list validated.
4. **Phase 4 — planner/executor split for Tier 2.** Replace step-by-step ReAct with plan-once, verify-on-deviation.
5. **Phase 5 — evaluation harness.** Ideally build alongside Phase 1, not after everything else — you want the numbers as you go, not just at the end.

## Summary of what changed vs. the original proposal

- Kept: normalization, RapidFuzz layer, semantic embedding router, ambiguity margin, risk-weighted confidence thresholds, intent registry, location resolver, planner/executor split, evaluation dataset.
- Changed: **Groq → small local Ollama model.** Same role (classification fallback + complex planning), same JSON-schema-constrained approach, but zero cloud dependency — keeps the project's fully-local/free constraint intact from V1 through V3.
