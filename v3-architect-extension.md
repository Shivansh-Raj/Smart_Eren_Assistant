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

---

# Browser & Cross-App Agent Functionality

This covers commands like:

- `open google, go to search bar, search "nvidia stock", copy the value, paste into notepad`
- `go to brave search, search spotify, and play the first song`

These are multi-step, cross-application, and involve at least one step (reading a stock price, finding a play button) that isn't knowable in advance — so they belong entirely in **Tier 2 (Planner → Executor → Verifier)**, reached only after L1–L4 routing fails to match a simple intent. Nothing here changes the routing pipeline above; it's new tooling and loop structure *inside* Tier 2.

## New tool category: browser tools (Playwright)

Add a `browser_*` tool group alongside the existing 21 tools, backed by Playwright:

| Tool | What it does |
|---|---|
| `browser_open` | Launch a Playwright-controlled Chromium/Brave instance (not attach to the user's normal browser — same decision already made for V3: `context.new_page()` reuse within a session, never arbitrary attachment) |
| `browser_navigate` | Go to a URL |
| `browser_find_element` | Resolve a target (search bar, button, link) — **DOM/accessibility tree first** |
| `browser_click` | Click a resolved element |
| `browser_type` | Type into a resolved input |
| `browser_extract_text` | Read text/value from a resolved element |
| `browser_wait_for_load` | Wait for navigation/network-idle before the next step |
| `browser_screenshot` | Fallback only — vision/OCR resolution when DOM/AX fails |

**Resolution hierarchy (reuse the V3 decision already made for desktop UI):** try the accessibility tree / DOM selector first (`aria-label`, `role`, text content, `id`) — this is fast, exact, and free. Only fall back to screenshot + vision/OCR + Set-of-Mark grid disambiguation when the element has no usable DOM signal — icon-only buttons being the classic case (a Spotify play button has no visible text, often just an `aria-label="Play"` — check that before ever taking a screenshot).

**Session/profile:** launch Playwright with a **persistent user-data-dir** (a local profile folder), not a fresh incognito context each time. This lets logged-in state (Spotify web session, etc.) persist across runs — still 100% local, no cloud involved, just a folder on disk.

## Cross-app bridge

The "copy value, paste into notepad" half of the task is just existing tools chained after a browser tool: `browser_extract_text` → `set_clipboard` → `open_application("notepad")` → `focus_window("notepad")` → `key_press("ctrl+v")`. No new capability needed here — the planner just needs to know browser tools and desktop tools can be freely mixed in one plan.

## Example plan traces

**"open google, search nvidia stock, copy value, paste into notepad"**

```
1. browser_open()
2. browser_navigate("https://google.com")
3. browser_find_element("search bar")        # DOM: role=combobox / textarea
4. browser_type("nvidia stock")
5. key_press("enter")
6. browser_wait_for_load()
7. browser_extract_text("stock price")        # DOM first; verify result looks like a price
8. set_clipboard(<extracted value>)
9. open_application("notepad")
10. focus_window("notepad")
11. key_press("ctrl+v")
```

**"go to brave search, search spotify, play the first song"**

```
1. browser_open()
2. browser_navigate("https://search.brave.com")
3. browser_find_element("search bar") → browser_type("spotify") → key_press("enter")
4. browser_wait_for_load()
5. browser_find_element("first result link") → browser_click()
6. browser_wait_for_load()
7. browser_find_element("play button")        # icon-only → aria-label check → vision/grid fallback
8. browser_click()
```

Note the ambiguity in step 5 — "spotify" could resolve to the website or an installed desktop app. Treat this the same as the Location Resolver: known-alias check (is Spotify installed and aliased?) → otherwise default to "first search result" with a stated assumption, and let the user correct it.

## The Tier 2 loop, formalized as a state machine

This is exactly the Planner → Executor → Verifier structure already specified above, just with concrete states:

```
PLAN            (one LLM call → ordered step list)
   │
   ▼
EXECUTE STEP    (run one tool call)
   │
   ▼
VERIFY          (did the observed state match the expected outcome?)
   │
   ├── match, more steps remain ──► EXECUTE STEP (next)
   ├── match, no steps remain    ──► DONE
   ├── mismatch, retries left    ──► REPLAN (adjust remaining steps only)
   └── mismatch, retries exhausted ─► FAILED (report to user, no silent guessing)
```

Verification stays cheap where possible: check DOM state or a returned value pattern (e.g. extracted text matches a currency/number regex) before falling back to a screenshot. Only re-observe visually when the tool's outcome genuinely can't be confirmed otherwise — same principle as the desktop-side "don't OCR after every action" rule already in the base V3 plan.

## Should you use LangGraph? Yes, but scoped narrowly

**Use it, but only for the Tier 2 loop above — not for L1–L4 routing.** Routing should stay a plain deterministic function chain (regex → fuzzy → semantic → local LLM); wrapping that in a graph framework would be pure overhead for something that's already a simple waterfall.

Where LangGraph earns its place is exactly the state machine described above: Plan → Execute → Verify → (loop / replan / done / fail) is a graph with conditional edges and cycles, which is precisely what LangGraph is built for, instead of hand-rolling a `while` loop with a growing pile of `if` statements to track retries, step index, and error counts.

**Concrete benefits for this project:**
- **Conditional edges** map directly to the verify → next-step / replan / done / failed branching above.
- **Built-in state object** (a `TypedDict`) replaces your own ad-hoc "history" tracking — plan, step index, last observation, consecutive error count all live in one typed structure the graph passes between nodes.
- **Checkpointing/persistence** (e.g. a local SQLite checkpointer) gives you session continuity across turns almost for free — useful for your existing `SessionContext` pattern (follow-up commands reusing the last app/region), extended naturally to "resume this browser task where it left off."
- **Retry/error edges** are declarative instead of nested try/excepts inside the loop.

**Staying fully local with LangGraph:**
- Model access via `langchain-ollama`'s `ChatOllama` — talks to your existing local Ollama server, no API key, no cloud call.
- LangGraph itself makes no network calls to run the graph. The one thing to explicitly disable is **LangSmith tracing** (LangChain's optional cloud observability product) — set `LANGCHAIN_TRACING_V2=false` (or simply don't set a `LANGCHAIN_API_KEY`) so nothing phones home. Worth a one-line comment in `config.py` so this doesn't silently regress later.
- Checkpointer: use `SqliteSaver` (or `MemorySaver` if you don't need cross-restart persistence) — both local files, nothing hosted.

**Honest trade-off:** LangGraph is a real dependency with its own abstractions and a learning curve, and your loop (5 states, straightforward branching) is genuinely simple enough to hand-roll in maybe 100 lines with no framework at all. If you want zero new dependencies and full control, hand-rolling is a completely reasonable choice and won't meaningfully hurt you at this scale. LangGraph starts paying for itself once the loop grows more states (e.g. adding a dedicated "ask user for disambiguation" node, parallel step execution, or multi-session resumability) — if you expect to stop there, skip it; if you expect the agent loop to keep growing in complexity, it's worth adopting now rather than migrating later.

**Recommendation:** adopt it for Phase 4 (planner/executor split) specifically, keep routing (Phases 1–3) framework-free.

## New/updated build order

Phases 1–3 (routing) and 5 (evaluation) are unchanged from above. Phase 4 is now:

**Phase 4 — Tier 2 rebuild:**
1. Add `browser_*` tool group (Playwright, persistent profile, DOM/AX-first resolution).
2. Extend the icon-only vision fallback (Set-of-Mark + section-grid, already used for desktop) to browser screenshots.
3. Implement the Plan → Execute → Verify state machine — LangGraph if you want persistence/checkpointing and are comfortable with the dependency, hand-rolled if you want to stay minimal.
4. Add cross-app step chaining in the planner's prompt (it needs to know browser tools and desktop tools compose freely in one plan).
5. Add ambiguity handling for cross-app targets ("spotify" website vs. app) via the same Location-Resolver-style known-alias → ask-user pattern.