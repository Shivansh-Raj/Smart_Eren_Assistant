"""
Plan → Execute → Verify state machine for the Tier 2 planner.

Hand-rolled implementation with explicit named states and clean transitions.
LangGraph (if installed) can be swapped in later — the state shape maps 1:1.

States
------
planning   → executing:  plan generated
planning   → failed:     LLM returned nothing

executing  → verifying:  step ran, needs_verify=True
executing  → executing:  step ran, needs_verify=False, more steps remain
executing  → validating: last step ran (always validate end-to-end)

verifying  → executing:  verified OK, more steps remain
verifying  → validating: verified OK, last step
verifying  → replanning: verification failed, retries < MAX_RETRIES
verifying  → failed:     retries exhausted

validating → done:       goal confirmed achieved (OCR + LLM check)
validating → replanning: goal not yet achieved, retries remaining
validating → failed:     goal not achieved, retries exhausted

replanning → executing:  new plan generated
replanning → failed:     LLM failed to replan
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Any


@dataclass
class _S:
    """Internal state bag — not user-facing."""
    goal: str
    plan: list[dict] = field(default_factory=list)
    step_idx: int = 0
    retries: int = 0
    history: list[dict] = field(default_factory=list)
    last_result: dict = field(default_factory=dict)
    status: str = "planning"   # see module docstring
    final_result: str = ""


class PlanExecuteGraph:
    """
    State machine that runs one complex task through planning → deterministic execution.

    Parameters
    ----------
    plan_fn          : (goal: str) -> list[dict] | None
    execute_fn       : (step: dict) -> dict
    verify_fn        : (expect: str, result: dict) -> bool  — per-step check
    final_verify_fn  : (goal: str) -> bool  — end-to-end check via OCR + LLM
    on_step          : optional callback(step_num, tool, args, result)
    """

    MAX_RETRIES = 2

    def __init__(
        self,
        plan_fn: Callable[[str], list[dict] | None],
        execute_fn: Callable[[dict], dict],
        verify_fn: Callable[[str, dict], bool],
        final_verify_fn: Callable[[str], bool] | None = None,
        on_step: Callable | None = None,
        on_validate: Callable[[bool], None] | None = None,
    ):
        self._plan_fn = plan_fn
        self._execute_fn = execute_fn
        self._verify_fn = verify_fn
        self._final_verify_fn = final_verify_fn
        self._on_step = on_step
        self._on_validate = on_validate

    # ── Public ────────────────────────────────────────────────────────────────

    def run(self, goal: str) -> str:
        """Run the state machine until done or failed. Returns final_result string."""
        s = _S(goal=goal)
        _DISPATCH = {
            "planning":   self._do_plan,
            "executing":  self._do_execute,
            "verifying":  self._do_verify,
            "validating": self._do_validate,
            "replanning": self._do_replan,
        }
        while s.status not in ("done", "failed"):
            _DISPATCH[s.status](s)
        return s.final_result

    # ── State handlers ────────────────────────────────────────────────────────

    def _do_plan(self, s: _S) -> None:
        plan = self._plan_fn(s.goal)
        if plan:
            s.plan = plan
            s.step_idx = 0
            s.retries = 0
            s.history = []
            s.status = "executing"
        else:
            s.status = "failed"
            s.final_result = "FAILED: Could not generate a plan."

    def _do_execute(self, s: _S) -> None:
        if s.step_idx >= len(s.plan):
            s.status = "validating"
            return

        step = s.plan[s.step_idx]
        result = self._execute_fn(step)
        s.last_result = result
        s.history.append({"step": step, "result": result})

        if self._on_step:
            self._on_step(s.step_idx + 1, step.get("tool", "?"), step.get("args", {}), result)

        if step.get("needs_verify"):
            s.status = "verifying"
        else:
            s.step_idx += 1
            if s.step_idx >= len(s.plan):
                s.status = "validating"   # always validate end-to-end after last step
            # else: stay in "executing" for the next step

    def _do_verify(self, s: _S) -> None:
        step = s.plan[s.step_idx]
        ok = self._verify_fn(step.get("expect", ""), s.last_result)

        if ok:
            s.retries = 0
            s.step_idx += 1
            if s.step_idx >= len(s.plan):
                s.status = "validating"   # all steps verified — now check full goal
            else:
                s.status = "executing"
        else:
            s.retries += 1
            if s.retries >= self.MAX_RETRIES:
                s.status = "failed"
                s.final_result = (
                    f"FAILED: Step {s.step_idx + 1} ({step.get('tool')}) "
                    f"verification failed after {self.MAX_RETRIES} retries. "
                    f"Last result: {s.last_result}"
                )
            else:
                s.status = "replanning"

    def _do_validate(self, s: _S) -> None:
        """End-to-end goal check: OCR the screen, ask Groq if the goal was achieved."""
        if self._final_verify_fn is None:
            s.status = "done"
            s.final_result = "DONE: Task completed."
            return

        achieved = self._final_verify_fn(s.goal)
        if self._on_validate:
            self._on_validate(achieved)
        if achieved:
            s.status = "done"
            s.final_result = "DONE: Task completed and verified."
        else:
            s.retries += 1
            if s.retries >= self.MAX_RETRIES:
                s.status = "failed"
                s.final_result = (
                    "FAILED: Goal could not be verified on screen "
                    f"after {self.MAX_RETRIES} attempts."
                )
            else:
                s.status = "replanning"

    def _do_replan(self, s: _S) -> None:
        # Two possible origins:
        # • from _do_verify: step_idx points to the failing step (in-range)
        # • from _do_validate: step_idx == len(plan) (all steps ran, goal unverified)
        if s.step_idx < len(s.plan):
            failing_step = s.plan[s.step_idx].get("tool", "?")
            remaining_goal = (
                f"Original goal: {s.goal}\n"
                f"Completed {s.step_idx} of {len(s.plan)} steps.\n"
                f"Step {s.step_idx + 1} ({failing_step}) failed: {s.last_result}.\n"
                "Generate a new plan to complete the remaining task from the current state."
            )
        else:
            # All steps ran but goal was not confirmed on screen — restart from scratch.
            remaining_goal = (
                f"Goal: {s.goal}\n"
                "All steps completed but the outcome could not be verified on screen. "
                "Generate a fresh plan to achieve the goal."
            )
        new_plan = self._plan_fn(remaining_goal)
        if new_plan:
            s.plan = new_plan
            s.step_idx = 0
            s.retries = 0
            s.status = "executing"
        else:
            s.status = "failed"
            s.final_result = "FAILED: Re-plan unsuccessful."
