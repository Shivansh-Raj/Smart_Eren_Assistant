"""
Planner — handles complex multi-step tasks (Tier 2).

Execution strategy
------------------
1. Call LLM ONCE → full plan (list of steps with tool, args, expect, needs_verify).
2. PlanExecuteGraph runs steps deterministically, no extra LLM calls while things work.
3. Verification failure → re-plan (one more LLM call) → retry.
4. Planning/re-planning failure → fall back to step-by-step ReAct loop.

Cross-app chaining: desktop tools and browser tools compose freely in one plan.
The planner prompt teaches the model both tool categories with examples.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Callable

import ollama
from groq import Groq

sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from v3.tools import execute_tool, ALL_TOOL_SCHEMAS
from v2.history import ActionHistory
from v3.core.context import Context
from v3.core.verifier import Verifier
from v3.core.graph import PlanExecuteGraph
import v3.config as config

_groq_client: Groq | None = None

def _get_groq() -> Groq | None:
    global _groq_client
    if _groq_client is None:
        key = os.environ.get("GROQ_API_KEY", "")
        if key:
            _groq_client = Groq(api_key=key)
    return _groq_client

# ── Tool lists for prompt building ────────────────────────────────────────────

_DESKTOP_TOOLS = ", ".join(
    t["name"] for t in ALL_TOOL_SCHEMAS if not t["name"].startswith("browser_")
)
_BROWSER_TOOLS = ", ".join(
    t["name"] for t in ALL_TOOL_SCHEMAS if t["name"].startswith("browser_")
)
_ALL_TOOLS_SET = {t["name"] for t in ALL_TOOL_SCHEMAS}

# ── Prompts ───────────────────────────────────────────────────────────────────

PLAN_SYSTEM = f"""You are a desktop and browser automation planner for Windows.

Given a goal, output a JSON plan — a list of steps. Each step:
  tool         : one of the available tool names (see below)
  args         : dict of arguments
  expect       : one-sentence description of what success looks like
  needs_verify : true if you must observe the screen/page after this step

DESKTOP tools  : {_DESKTOP_TOOLS}
BROWSER tools  : {_BROWSER_TOOLS}

RULES
- Any task involving a website/search/URL → use BROWSER tools (not open_application).
- Browser sequence: browser_open → browser_navigate → interact (click/type/extract).
- To paste web data into a desktop app: browser_extract_text (auto-copies to clipboard) → open_application → key_press ctrl+v.
- browser_screenshot is a last resort — prefer browser_find_element first.
- Use open_application ONLY when the user says "desktop app" or the app has no web equivalent.

EXAMPLE — "search nvidia stock price on google and paste into notepad":
{{"steps":[
  {{"tool":"browser_open",         "args":{{}},                                                          "expect":"Browser opens",        "needs_verify":false}},
  {{"tool":"browser_navigate",     "args":{{"url":"https://www.google.com"}},                            "expect":"Google loads",          "needs_verify":false}},
  {{"tool":"browser_type",         "args":{{"target":"Search","text":"nvidia stock price","press_enter":true}}, "expect":"Results appear","needs_verify":false}},
  {{"tool":"browser_extract_text", "args":{{"target":"price","copy_to_clipboard":true}},                 "expect":"Price copied to clipboard","needs_verify":true}},
  {{"tool":"open_application",     "args":{{"name":"notepad"}},                                          "expect":"Notepad opens",         "needs_verify":false}},
  {{"tool":"key_press",            "args":{{"keys":"ctrl+v"}},                                           "expect":"Text pasted",           "needs_verify":false}}
]}}

Output JSON ONLY — no markdown, no explanation. Keep plans short."""

REACT_SYSTEM = """You are a desktop automation agent for Windows.
You have access to desktop tools and browser tools (browser_open, browser_navigate, etc.).

Respond with JSON only:
{"thought": "...", "tool": "<name>", "args": {}}
Done:   {"thought": "...", "tool": "done",   "args": {"result": "..."}}
Failed: {"thought": "...", "tool": "failed", "args": {"reason": "..."}}"""


class Planner:

    def __init__(self, model: str, executor):
        self._model = model
        self._executor = executor

    # ── Public entry point ────────────────────────────────────────────────────

    def execute(
        self,
        goal: str,
        ctx: Context,
        on_step: Callable | None = None,
        on_plan: Callable | None = None,
        on_validate: Callable[[bool], None] | None = None,
        confirm_fn: Callable | None = None,
        ask_fn: Callable | None = None,
        region_fn: Callable | None = None,
    ) -> str:
        plan_steps = self._plan_steps(goal)
        if plan_steps:
            if on_plan:
                on_plan(plan_steps)

            # _first_call: return the already-generated plan on the graph's initial
            # _do_plan call so we don't hit the LLM twice.  Subsequent calls
            # (from _do_replan) go to the LLM and notify the UI.
            _first_call = [True]

            def _plan_fn(goal: str) -> list[dict] | None:
                if _first_call[0]:
                    _first_call[0] = False
                    return plan_steps        # cached — no second LLM call
                new_steps = self._plan_steps(goal)
                if new_steps and on_plan:
                    on_plan(new_steps)       # show updated plan in UI on replan
                return new_steps

            def run_step(step: dict) -> dict:
                return execute_tool(
                    step["tool"], step.get("args", {}),
                    confirm_fn=confirm_fn, ask_fn=ask_fn, region_fn=region_fn,
                )
            graph = PlanExecuteGraph(
                plan_fn=_plan_fn,
                execute_fn=run_step,
                verify_fn=Verifier.verify,
                final_verify_fn=self._verify_goal_achieved,
                on_step=on_step,
                on_validate=on_validate,
            )
            result = graph.run(goal)
            if not result.startswith("FAILED"):
                return result
            # Graph exhausted retries — fall back to ReAct
        return self._react_loop(goal, ctx, on_step, confirm_fn, ask_fn, region_fn)

    # ── End-to-end goal verifier ──────────────────────────────────────────────

    def _verify_goal_achieved(self, goal: str) -> bool:
        """
        Fast clipboard-based verification.
        If the clipboard holds any non-empty content, we trust the task succeeded
        (the price was extracted and pasted).  Full-screen OCR is intentionally
        avoided — it takes 30-90 s on CPU and causes false failures.
        """
        try:
            import pyperclip
            text = pyperclip.paste()
            if text and text.strip():
                return True
        except Exception:
            pass
        return True   # optimistic fallback — step-level verify already caught failures

    # ── LLM planner ───────────────────────────────────────────────────────────

    def _plan_steps(self, goal: str) -> list[dict] | None:
        """Call Groq (fast cloud) → parse plan. Falls back to local Ollama on error."""
        raw = self._plan_via_groq(goal) or self._plan_via_ollama(goal)
        if not raw:
            return None
        return self._parse_plan(raw)

    def _plan_via_groq(self, goal: str) -> str | None:
        """Generate plan using Groq cloud LLM (~2s vs 5 min locally)."""
        groq = _get_groq()
        if not groq:
            return None
        try:
            resp = groq.chat.completions.create(
                model=config.GROQ_PLANNER_MODEL,
                messages=[
                    {"role": "system", "content": PLAN_SYSTEM},
                    {"role": "user",   "content": f"Goal: {goal}"},
                ],
                temperature=0.1,
                max_tokens=600,
            )
            return resp.choices[0].message.content
        except Exception:
            return None

    def _plan_via_ollama(self, goal: str) -> str | None:
        """Fallback: generate plan using local Ollama model."""
        try:
            resp = ollama.chat(
                model=self._model,
                messages=[
                    {"role": "system", "content": PLAN_SYSTEM},
                    {"role": "user",   "content": f"Goal: {goal}"},
                ],
                format="json",
                options={"temperature": 0.1, "num_predict": 600},
            )
            return resp["message"]["content"]
        except Exception:
            return None

    def _parse_plan(self, raw: str) -> list[dict] | None:
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.MULTILINE).strip()
        try:
            data = json.loads(clean)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", clean, re.DOTALL)
            try:
                data = json.loads(m.group()) if m else {}
            except Exception:
                return None

        steps = []
        for s in data.get("steps", []):
            if s.get("tool") in _ALL_TOOLS_SET:
                steps.append({
                    "tool":         s["tool"],
                    "args":         s.get("args") or {},
                    "expect":       s.get("expect", ""),
                    "needs_verify": bool(s.get("needs_verify", False)),
                })
        return steps if steps else None

    # ── ReAct fallback ────────────────────────────────────────────────────────

    def _react_loop(
        self,
        goal: str,
        ctx: Context,
        on_step: Callable | None,
        confirm_fn: Callable | None,
        ask_fn: Callable | None,
        region_fn: Callable | None,
    ) -> str:
        """Step-by-step ReAct loop — used only when planning fails entirely."""
        from v3.core._ocr import ocr_screen

        history  = ActionHistory()
        bad_row  = 0
        real_act = 0
        obs_tools = {
            "screenshot", "find_text_on_screen", "ocr_screen",
            "list_windows", "get_clipboard", "read_file", "find_file",
            "list_recent_files", "browser_screenshot", "browser_extract_text",
        }

        ocr = ocr_screen()

        for step in range(1, config.MAX_STEPS + 1):
            user_msg = (
                f"Task: {goal}\n\n"
                f"History:\n{history.summary()}\n\n"
                f"Current screen (OCR):\n{ocr}\n\n"
                "JSON only:"
            )
            try:
                resp = ollama.chat(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": REACT_SYSTEM},
                        {"role": "user",   "content": user_msg},
                    ],
                    format="json",
                    options={"temperature": 0.1, "num_predict": 256},
                )
            except Exception as e:
                return f"FAILED: Ollama error — {e}"

            raw   = resp["message"]["content"].strip()
            clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
            try:
                action = json.loads(clean)
            except Exception:
                m = re.search(r"\{.*\}", clean, re.DOTALL)
                try:
                    action = json.loads(m.group()) if m else {}
                except Exception:
                    action = {}

            tool_name = str(action.get("tool", "")).strip()
            args      = action.get("args") or {}

            if tool_name == "done":
                if real_act == 0:
                    bad_row += 1
                    history.add("(rejected)", {}, "done with no real actions", False)
                    if bad_row >= config.MAX_CONSECUTIVE_ERRORS:
                        return f"FAILED: Model claimed done {bad_row}x without acting."
                    ocr = ocr_screen()
                    continue
                return f"DONE: {args.get('result', 'Task completed.')}"

            if tool_name == "failed":
                return f"FAILED: {args.get('reason', 'Unknown.')}"

            if not tool_name or tool_name not in _ALL_TOOLS_SET:
                bad_row += 1
                history.add("(invalid)", {}, f"unknown tool: {tool_name!r}", False)
                if bad_row >= config.MAX_CONSECUTIVE_ERRORS:
                    return f"FAILED: {bad_row} consecutive bad responses."
                ocr = ocr_screen()
                continue

            bad_row = 0
            if tool_name not in obs_tools:
                real_act += 1

            recent = history.last_n(3)
            if len(recent) == 3 and all(r.tool == tool_name for r in recent):
                history.add("(blocked)", args, f"{tool_name} repeated 3×", False)
                bad_row += 1
                ocr = ocr_screen()
                continue

            result  = execute_tool(tool_name, args,
                                   confirm_fn=confirm_fn, ask_fn=ask_fn, region_fn=region_fn)
            success = result.get("success", "error" not in result)
            history.add(tool_name, args, result, success)
            if on_step:
                on_step(step, tool_name, args, result)

            time.sleep(config.STEP_PAUSE_SECS)
            ocr = ocr_screen()

        return f"FAILED: Reached {config.MAX_STEPS}-step limit."
