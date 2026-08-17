"""
Core V2 agent loop — ReAct (Reasoning + Acting) over Ollama.

Each step:
  1. Send system prompt + action history + current screenshot + task to the LLM.
  2. Parse LLM's JSON response → { thought, tool, args }.
  3. Execute the tool.
  4. Capture a fresh screenshot to observe the result.
  5. Repeat until the LLM emits tool="done" or "failed", or MAX_STEPS reached.

Using JSON-structured responses (not native function-calling) means this works
with any Ollama vision model regardless of whether it supports tool-calling.
"""

import json
import re
import time
import sys
from pathlib import Path
from typing import Callable

import ollama

sys.path.insert(0, str(Path(__file__).parent.parent))
import v2.config as config
from v2.history import ActionHistory
from v2.tools import TOOL_SCHEMAS, execute_tool, tool_screenshot

# ─── Prompt ──────────────────────────────────────────────────────────────────

_TOOLS_BLOCK = "\n".join(
    f"- {t['name']}({', '.join(f'{k}: {v}' for k, v in t['parameters'].items())}): {t['description']}"
    for t in TOOL_SCHEMAS
)

SYSTEM = f"""You are a visual desktop computer agent. You autonomously control a Windows PC to complete tasks.

## Available tools
{_TOOLS_BLOCK}

## Response format
Always respond with a single valid JSON object — no markdown, no extra text:

{{
  "thought": "what I observe on screen and why I'm choosing this action",
  "tool": "<tool_name>",
  "args": {{ ... }}
}}

Signal completion with:
  "tool": "done",   "args": {{"result": "clear summary of what was accomplished"}}

Signal failure with:
  "tool": "failed", "args": {{"reason": "why the task could not be completed"}}

## Rules
1. Always call screenshot first and after any important action to verify state.
2. Use find_text_on_screen to get reliable click coordinates — never guess pixels.
3. If a UI element is not visible, scroll or open the relevant menu to reveal it.
4. Never repeat an action that already failed — try a different approach.
5. Call ask_user before any destructive or irreversible action.
6. If you see an error message, read it with ocr_screen before deciding next steps.
7. When the task is done, end with tool=done and summarise what you achieved.
"""


# ─── Agent loop ──────────────────────────────────────────────────────────────

def run_task(task: str, on_step: Callable | None = None) -> str:
    """
    Execute `task` using the Ollama vision agent.

    on_step(step, tool, args, result) — optional progress callback.
    Returns the agent's final summary string (starts with DONE: or FAILED:).
    """
    history = ActionHistory()

    def confirm(question: str) -> str:
        print(f"\n[Confirmation needed] {question}")
        return input("yes/no: ").strip()

    # Take initial screenshot
    shot = tool_screenshot({})
    current_image_b64 = shot["_image_b64"]

    for step in range(1, config.MAX_STEPS + 1):
        # Build the user message for this step
        user_content = (
            f"Task: {task}\n\n"
            f"Action history (last 8 steps):\n{history.summary()}\n\n"
            f"Current screen is attached. What is your next action?"
        )

        messages = [
            {
                "role":    "user",
                "content": user_content,
                "images":  [current_image_b64],
            }
        ]

        # Call Ollama
        try:
            response = ollama.chat(
                model=config.OLLAMA_MODEL,
                messages=[{"role": "system", "content": SYSTEM}] + messages,
                format="json",
                options={"temperature": 0.1, "num_predict": 512},
            )
        except Exception as e:
            err = str(e)
            if "connection" in err.lower() or "refused" in err.lower():
                return (
                    "FAILED: Cannot reach Ollama. Make sure it is running:\n"
                    "  1. Install from https://ollama.com\n"
                    f"  2. ollama pull {config.OLLAMA_MODEL}\n"
                    "  3. ollama serve"
                )
            return f"FAILED: Ollama error — {err}"

        raw = response["message"]["content"].strip()

        # Parse JSON — strip markdown fences if the model added them
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
        try:
            action = json.loads(clean)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", clean, re.DOTALL)
            try:
                action = json.loads(m.group()) if m else {}
            except Exception:
                action = {}

        tool_name = action.get("tool", "").strip()
        args      = action.get("args", {}) or {}
        thought   = action.get("thought", "")

        # Console progress
        thought_short = thought[:90] + "…" if len(thought) > 90 else thought
        print(f"  [{step:02d}] {thought_short}")
        print(f"        → {tool_name}({_fmt(args)})", flush=True)

        # Terminal conditions
        if tool_name == "done":
            result_text = args.get("result", "Task completed.")
            print()
            return f"DONE: {result_text}"

        if tool_name == "failed":
            reason = args.get("reason", "Unknown reason.")
            print()
            return f"FAILED: {reason}"

        if not tool_name or tool_name not in {s["name"] for s in TOOL_SCHEMAS}:
            history.add("(invalid)", {}, f"LLM returned unknown tool: {tool_name!r}", False)
            current_image_b64 = tool_screenshot({})["_image_b64"]
            continue

        # Execute
        result = execute_tool(tool_name, args, confirm_fn=confirm)
        success = result.get("success", "error" not in result)
        history.add(tool_name, args, result, success)

        if on_step:
            on_step(step, tool_name, args, result)

        # Capture new screen state (screenshot tool already returned an image)
        if tool_name == "screenshot" and "_image_b64" in result:
            current_image_b64 = result["_image_b64"]
        else:
            time.sleep(config.STEP_PAUSE_SECS)
            current_image_b64 = tool_screenshot({})["_image_b64"]

    return f"FAILED: Reached the {config.MAX_STEPS}-step limit without completing the task."


def _fmt(args: dict) -> str:
    parts = []
    for k, v in args.items():
        s = repr(v)
        parts.append(f"{k}={s[:45]}{'…' if len(s) > 45 else ''}")
    return ", ".join(parts)
