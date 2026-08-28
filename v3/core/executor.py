"""
Executor — maps an Intent to real tool calls.

Each _exec_<INTENT_NAME_LOWER> method handles one intent.
Slot values from L2/L3/L4 may be missing; executor asks the user when needed.
"""

import os
import re
import sys
import time
import pyautogui
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).parent.parent.parent))
from v3.tools import execute_tool
from v3.core.models import Intent
from v3.core.context import Context
from v3.core.location_resolver import LocationResolver


class Executor:

    def __init__(self, resolver: LocationResolver):
        self._resolver = resolver

    # ── Dispatch ──────────────────────────────────────────────────────────────

    def execute(
        self,
        intent: Intent,
        ctx: Context,
        confirm_fn: Callable | None = None,
        ask_fn: Callable | None = None,
        region_fn: Callable | None = None,
        on_step: Callable | None = None,
    ) -> str:
        fn_name = f"_exec_{intent.name.lower()}"
        fn = getattr(self, fn_name, None)
        if fn is None:
            return f"FAILED: No executor for intent '{intent.name}'"
        try:
            result = fn(intent, ctx, confirm_fn, ask_fn, region_fn, on_step)
            ctx.record(intent.name, result)
            return result
        except Exception as e:
            return f"FAILED: {e}"

    def _tool(self, name, args, confirm_fn=None, ask_fn=None, region_fn=None, on_step=None):
        result = execute_tool(name, args, confirm_fn=confirm_fn, ask_fn=ask_fn, region_fn=region_fn)
        if on_step:
            on_step(0, name, args, result)
        return result

    def _resolve(self, slots: dict, key: str, ask_fn, ctx: Context) -> str | None:
        raw = slots.get(key, "") or ""
        return self._resolver.resolve(raw, ask_fn, ctx)

    # ── File / folder ─────────────────────────────────────────────────────────

    def _exec_list_files(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        root = self._resolve(intent.slots, "raw_location", ask_fn, ctx)
        if not root:
            return "FAILED: No location provided."
        root_path = Path(root)
        if not root_path.is_dir():
            return f"FAILED: '{root}' is not a directory."
        try:
            entries = list(os.scandir(root))
        except PermissionError as exc:
            return f"FAILED: Cannot read '{root}': {exc}"

        ctx.update_directory(root)
        dirs  = sorted(e.name for e in entries if e.is_dir())
        files = sorted(e.name for e in entries if e.is_file())

        lines = [f"Contents of {root}:", f"{len(dirs)} folder(s),  {len(files)} file(s)"]
        if dirs:
            lines.append("\nFolders:")
            lines.extend(f"  {d}/" for d in dirs[:50])
            if len(dirs) > 50:
                lines.append(f"  ... and {len(dirs)-50} more")
        if files:
            lines.append("\nFiles:")
            for name in files[:100]:
                try:
                    sz = os.path.getsize(os.path.join(root, name))
                    sz_str = (f"{sz} B" if sz < 1024
                              else f"{sz//1024} KB" if sz < 1_048_576
                              else f"{sz//1_048_576} MB")
                except OSError:
                    sz_str = "?"
                lines.append(f"  {name}  ({sz_str})")
            if len(files) > 100:
                lines.append(f"  ... and {len(files)-100} more files")

        text = "\n".join(lines)
        self._tool("set_clipboard", {"text": text}, on_step=on_step)
        return f"DONE: {text[:2000]}"

    def _exec_find_python_files(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        root = self._resolve(intent.slots, "raw_location", ask_fn, ctx)
        if not root:
            return "FAILED: No location provided."

        ctx.update_directory(root)
        py_files = self._resolver.find_files_fast(root, ".py")
        check_errors = intent.slots.get("check_errors", False)

        lines = [f"Found {len(py_files)} Python files in {root}:"]
        if check_errors:
            import py_compile
            errors = []
            for f in py_files[:50]:
                try:
                    py_compile.compile(str(f), doraise=True)
                except py_compile.PyCompileError as e:
                    errors.append(f"  ✗ {f.relative_to(root)}: {e}")
            if errors:
                lines.append(f"\n{len(errors)} file(s) with errors:")
                lines.extend(errors[:20])
            else:
                lines.append("  No syntax/compile errors found.")
        else:
            lines.extend(f"  {f.relative_to(root)}" for f in py_files[:30])

        text = "\n".join(lines)
        self._tool("set_clipboard", {"text": text}, on_step=on_step)
        return f"DONE: {text[:1000]}"

    def _exec_read_file(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        path = intent.slots.get("path", "")
        if not path and ask_fn:
            path = ask_fn("Which file should I read? (full path)")
        if not path:
            return "FAILED: No file path provided."
        r = self._tool("read_file", {"path": path}, on_step=on_step)
        if "error" in r:
            return f"FAILED: {r['error']}"
        return f"DONE: {r['content'][:1500]}"

    # ── App control ───────────────────────────────────────────────────────────

    def _exec_open_app(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        app = intent.slots.get("app", "")
        if not app and ask_fn:
            app = ask_fn("Which app should I open?")
        if not app:
            return "FAILED: No app name provided."
        ctx.update_app(app)
        r = self._tool("open_application", {"name": app}, on_step=on_step)
        return f"DONE: Opened {app}." if r.get("success") else f"FAILED: {r.get('error', 'Could not open.')}"

    def _exec_close_app(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        app = intent.slots.get("app", "") or ctx.last_app or ""
        if not app and ask_fn:
            app = ask_fn("Which app should I close?")
        if not app:
            return "FAILED: No app specified."
        self._tool("focus_window", {"title": app}, on_step=on_step)
        time.sleep(0.3)
        self._tool("key_press", {"keys": "alt+f4"}, on_step=on_step)
        return f"DONE: Closed {app}."

    # ── Input ─────────────────────────────────────────────────────────────────

    def _exec_type_text(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        text = intent.slots.get("text", "")
        if not text and ask_fn:
            text = ask_fn("What text should I type?")
        if not text:
            return "FAILED: No text provided."
        r = self._tool("type_text", {"text": text}, on_step=on_step)
        return "DONE: Typed the text." if r.get("success") else f"FAILED: {r.get('error', '')}"

    def _exec_press_key(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        keys = intent.slots.get("keys", "")
        if not keys and ask_fn:
            keys = ask_fn("Which key or shortcut? (e.g. ctrl+s, enter, escape)")
        if not keys:
            return "FAILED: No key specified."
        r = self._tool("key_press", {"keys": keys}, on_step=on_step)
        return f"DONE: Pressed {keys}." if r.get("success") else f"FAILED: {r.get('error', '')}"

    def _exec_click(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        target = intent.slots.get("target", "")
        if not target and ask_fn:
            target = ask_fn("What should I click?")
        if not target:
            return "FAILED: No click target specified."
        r = self._tool("find_text_on_screen", {"text": target}, on_step=on_step)
        if not r.get("found"):
            return f"FAILED: Could not find '{target}' on screen."
        self._tool("click", {"x": r["x"], "y": r["y"]}, on_step=on_step)
        return f"DONE: Clicked '{target}'."

    def _exec_scroll(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        direction = intent.slots.get("direction", "down")
        clicks = int(intent.slots.get("clicks", 5))
        cx, cy = pyautogui.size()
        self._tool("scroll", {"x": cx // 2, "y": cy // 2, "direction": direction, "clicks": clicks}, on_step=on_step)
        return f"DONE: Scrolled {direction} {clicks}x."

    # ── Screen ────────────────────────────────────────────────────────────────

    def _exec_screenshot(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        r = self._tool("ocr_screen", {}, on_step=on_step)
        text = r.get("text", "(nothing detected)")
        return f"DONE: Screen content:\n{text[:800]}"

    def _exec_list_windows(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        r = self._tool("list_windows", {}, on_step=on_step)
        return "DONE: Open windows:\n" + "\n".join(r.get("windows", []))

    # ── Clipboard / region ────────────────────────────────────────────────────

    def _exec_copy_region(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        r = self._tool("select_region_and_copy", {}, confirm_fn=confirm_fn, ask_fn=ask_fn, region_fn=region_fn, on_step=on_step)
        if r.get("success"):
            return f"DONE: Copied {r.get('chars', '?')} characters to clipboard."
        return f"FAILED: {r.get('error', 'Region copy failed.')}"

    def _exec_copy_paste_region(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        paste_to = intent.slots.get("paste_to", "") or ""
        if not paste_to and ask_fn:
            paste_to = ask_fn("Which app should I paste into?")
        r = self._tool("select_region_and_copy", {"paste_to": paste_to},
                       confirm_fn=confirm_fn, ask_fn=ask_fn, region_fn=region_fn, on_step=on_step)
        if r.get("success"):
            return f"DONE: Copied and pasted into {paste_to}."
        return f"FAILED: {r.get('error', 'Region copy/paste failed.')}"

    def _exec_paste_into_app(self, intent, ctx, confirm_fn, ask_fn, region_fn, on_step) -> str:
        app = intent.slots.get("app", "") or ctx.last_app or ""
        if not app and ask_fn:
            app = ask_fn("Which app should I paste into?")
        if not app:
            return "FAILED: No app specified."
        self._tool("open_application", {"name": app}, on_step=on_step)
        time.sleep(0.6)
        r = self._tool("key_press", {"keys": "ctrl+v"}, on_step=on_step)
        return f"DONE: Pasted into {app}." if r.get("success") else f"FAILED: Paste failed."
