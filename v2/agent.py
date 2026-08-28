"""
V2 agent — hybrid execution engine.

Tier 1 (instant): regex pattern matcher handles common commands directly.
Tier 2 (slow):    Ollama LLM loop handles complex multi-step tasks.

This avoids the 30-60s LLM overhead for simple commands like "open notepad"
or "copy from region", which don't need an LLM to reason about.
"""

import re
import json
import time
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).parent.parent))
import v2.config as config
from v2.history import ActionHistory
from v2.tools import TOOL_SCHEMAS, execute_tool, tool_screenshot

# ─── Location resolution ─────────────────────────────────────────────────────

def _dynamic_aliases() -> dict[str, str]:
    """Build location aliases at call time — nothing hardcoded."""
    home = Path.home()
    aliases: dict[str, str] = {
        # Standard user folders
        "desktop":      str(home / "Desktop"),
        "documents":    str(home / "Documents"),
        "downloads":    str(home / "Downloads"),
        "pictures":     str(home / "Pictures"),
        "music":        str(home / "Music"),
        "videos":       str(home / "Videos"),
        "current":      str(Path.cwd()),
        "here":         str(Path.cwd()),
    }

    # User-defined aliases from config (highest priority)
    for alias, path in config.LOCATION_ALIASES.items():
        import os
        aliases[alias.lower()] = os.path.expandvars(os.path.expanduser(path))

    # "my project" / "this project" → nearest git repo above cwd
    git_root = _find_git_root(Path.cwd())
    if git_root:
        aliases["my project"]   = str(git_root)
        aliases["this project"] = str(git_root)
        aliases["project"]      = str(git_root)

    # VS Code most recent workspace
    vscode_recent = _vscode_recent_folder()
    if vscode_recent:
        aliases["my vs code project"] = str(vscode_recent)
        aliases["vscode project"]     = str(vscode_recent)
        aliases.setdefault("my project", str(vscode_recent))

    return aliases


def _find_git_root(start: Path) -> Path | None:
    """Walk up from start until a .git directory is found."""
    for parent in [start, *start.parents]:
        if (parent / ".git").exists():
            return parent
    return None


def _vscode_recent_folder() -> Path | None:
    """Read VS Code's storage.json and return the most recently opened folder."""
    import os, json as _json
    storage = Path(os.environ.get("APPDATA", "")) / "Code" / "User" / "globalStorage" / "storage.json"
    if not storage.exists():
        return None
    try:
        data = _json.loads(storage.read_text(encoding="utf-8", errors="ignore"))
        entries = data.get("openedPathsList", {}).get("workspaces3", [])
        for entry in entries:
            uri = entry if isinstance(entry, str) else entry.get("folderUri", "")
            if uri.startswith("file:///"):
                p = Path(uri[8:].replace("/", "\\") if "\\" not in uri else uri[8:])
                if p.exists():
                    return p
    except Exception:
        pass
    return None


def _resolve_location(task_lower: str, ask_fn) -> str | None:
    """
    Resolve a location from a task string.
    Priority: explicit path → config/dynamic aliases → ask user.
    Returns an absolute path string, or None if user cancelled.
    """
    import os

    # 1. Explicit absolute path (e.g. D:\..., C:\..., /home/...)  — checked FIRST
    #    Match a path that looks like a drive letter or Unix root
    m = re.search(r'([A-Za-z]:[/\\][^\s,]*|/[^\s,]+)', task_lower)
    if m:
        p = os.path.expandvars(os.path.expanduser(m.group(1)))
        if Path(p).exists():
            return p

    # 2. Config + dynamic aliases (voice-friendly names)
    aliases = _dynamic_aliases()
    for alias in sorted(aliases, key=len, reverse=True):
        if alias in task_lower:
            return aliases[alias]

    # 3. Ask user
    if ask_fn:
        hint = "Where should I search?\n\nYou can say things like:\n"
        hint += "\n".join(f"  • '{a}'" for a in sorted(aliases)[:8])
        answer = ask_fn(hint)
        if answer:
            return os.path.expandvars(os.path.expanduser(answer.strip()))
        return None

    return str(Path.cwd())


def _find_files_fast(root: str, extension: str = ".py") -> list[Path]:
    """Depth-limited, skip-dir-aware file search — much faster than rglob on large trees."""
    import os as _os
    results = []
    skip = config.FILE_SEARCH_SKIP_DIRS
    max_depth = config.FILE_SEARCH_MAX_DEPTH
    max_files = config.FILE_SEARCH_MAX_FILES
    root_path = Path(root)

    for dirpath, dirnames, filenames in _os.walk(root):
        depth = len(Path(dirpath).relative_to(root_path).parts)
        if depth >= max_depth:
            dirnames.clear()
            continue
        dirnames[:] = [d for d in dirnames if d not in skip]
        for f in filenames:
            if f.endswith(extension):
                results.append(Path(dirpath) / f)
                if len(results) >= max_files:
                    return results
    return results


# ─── Tier 1: direct pattern matcher ─────────────────────────────────────────

def _direct_execute(task: str, on_step, confirm_fn, ask_fn, region_fn) -> str | None:
    """
    Try to handle the task with a regex pattern — no LLM needed.
    Returns a DONE/FAILED string on match, or None to fall through to LLM.
    """
    t = task.strip()
    tl = t.lower()

    def run(tool, args):
        result = execute_tool(tool, args,
                              confirm_fn=confirm_fn,
                              ask_fn=ask_fn,
                              region_fn=region_fn)
        if on_step:
            on_step(1, tool, args, result)
        return result

    # ── copy from region [and paste into <app>] ───────────────────────────
    m = re.search(
        r'copy[\w\s]*(?:region|area|this)[\w\s,]*(?:and\s+)?paste\s+(?:it\s+)?into\s+(\w[\w\s]*)',
        tl)
    if m:
        app = m.group(1).strip()
        r = run("select_region_and_copy", {"paste_to": app})
        if r.get("success"):
            return f"DONE: Copied text and pasted into {app}."
        return f"FAILED: {r.get('error', 'Region copy failed')}"

    if re.search(r'copy[\w\s]*(?:region|area|this)', tl):
        r = run("select_region_and_copy", {})
        if r.get("success"):
            return f"DONE: Copied text to clipboard — {r.get('chars', '?')} characters."
        return f"FAILED: {r.get('error', 'Region copy failed')}"

    # ── paste into <app> ──────────────────────────────────────────────────
    m = re.search(r'paste\s+(?:it\s+)?into\s+(\w[\w\s]*)', tl)
    if m:
        app = m.group(1).strip()
        r = run("open_application", {"name": app})
        time.sleep(0.6)
        r2 = run("key_press", {"keys": "ctrl+v"})
        if r2.get("success"):
            return f"DONE: Pasted into {app}."
        return f"FAILED: Could not paste into {app}."

    # ── open <app>  (simple: no multi-step words after the app name) ─────
    _STEP_WORDS = {"go", "click", "button", "menu", "then", "under",
                   "recent", "file", "find", "show", "select", "navigate"}
    m = re.search(r'^open\s+([\w][\w\s]{0,25})$', tl)
    if m:
        app = m.group(1).strip()
        # Reject if it reads like a multi-step instruction
        if not any(w in app.split() for w in _STEP_WORDS):
            r = run("open_application", {"name": app})
            if r.get("success"):
                return f"DONE: Opened {app}."
            return f"FAILED: Could not open {app} — {r.get('error', '')}"

    # ── close <app> ───────────────────────────────────────────────────────
    m = re.search(r'^close\s+(.+)$', tl)
    if m:
        app = m.group(1).strip()
        r = run("focus_window", {"title": app})
        run("key_press", {"keys": "alt+f4"})
        return f"DONE: Closed {app}."

    # ── type <text> ───────────────────────────────────────────────────────
    m = re.search(r'^(?:type|write|enter)\s+(.+)$', tl)
    if m:
        text = m.group(1).strip().strip('"\'')
        r = run("type_text", {"text": text})
        if r.get("success"):
            return f"DONE: Typed the text."
        return f"FAILED: {r.get('error', '')}"

    # ── press <key> ───────────────────────────────────────────────────────
    m = re.search(r'^press\s+(.+)$', tl)
    if m:
        keys = m.group(1).strip()
        r = run("key_press", {"keys": keys})
        return f"DONE: Pressed {keys}." if r.get("success") else f"FAILED: {r.get('error','')}"

    # ── click <text> ──────────────────────────────────────────────────────
    m = re.search(r'^click\s+(?:on\s+)?(.+)$', tl)
    if m:
        target = m.group(1).strip().strip('"\'')
        r = run("find_text_on_screen", {"text": target})
        if r.get("found"):
            run("click", {"x": r["x"], "y": r["y"]})
            return f"DONE: Clicked '{target}'."
        return f"FAILED: Could not find '{target}' on screen."

    # ── scroll up / down ──────────────────────────────────────────────────
    m = re.search(r'scroll\s+(up|down)(?:\s+(\d+))?', tl)
    if m:
        direction = m.group(1)
        clicks    = int(m.group(2)) if m.group(2) else 5
        import pyautogui
        cx, cy = pyautogui.size()
        r = run("scroll", {"x": cx // 2, "y": cy // 2, "direction": direction, "clicks": clicks})
        return f"DONE: Scrolled {direction}."

    # ── take screenshot / what's on screen ────────────────────────────────
    if re.search(r'screenshot|what.*(screen|open|showing)', tl):
        r = run("ocr_screen", {})
        text = r.get("text", "(nothing)")
        return f"DONE: Screen content:\n{text[:800]}"

    # ── list open windows ─────────────────────────────────────────────────
    if re.search(r'list.*window|what.*window|open.*app', tl):
        r = run("list_windows", {})
        return f"DONE: Open windows:\n" + "\n".join(r.get("windows", []))

    # ── list folder contents ──────────────────────────────────────────────
    # Matches: "list all files", "show files in my folder", "tell me files",
    #          "what files are in X", "what's in my project", "files present in X"
    if re.search(
        r'(?:list|show|tell|display|what)\b.*\b(?:files?|folders?|contents?|inside)'
        r'|(?:files?|folders?)\b.*\bpresent',
        tl,
    ) and not re.search(r'python\s+files?', tl):
        import os

        root = _resolve_location(tl, ask_fn)
        if not root:
            return "FAILED: No location provided."
        root_path = Path(root)
        if not root_path.is_dir():
            return f"FAILED: '{root}' is not a directory."
        try:
            entries = list(os.scandir(root))
        except PermissionError as exc:
            return f"FAILED: Cannot read '{root}': {exc}"

        dirs  = sorted(e.name for e in entries if e.is_dir())
        files = sorted(e.name for e in entries if e.is_file())

        lines = [f"Contents of {root}:", f"{len(dirs)} folder(s),  {len(files)} file(s)"]
        if dirs:
            lines.append("\nFolders:")
            lines.extend(f"  {d}/" for d in dirs[:50])
            if len(dirs) > 50:
                lines.append(f"  ... and {len(dirs) - 50} more")
        if files:
            lines.append("\nFiles:")
            for name in files[:100]:
                try:
                    sz = os.path.getsize(os.path.join(root, name))
                    if sz < 1024:
                        sz_str = f"{sz} B"
                    elif sz < 1_048_576:
                        sz_str = f"{sz // 1024} KB"
                    else:
                        sz_str = f"{sz // 1_048_576} MB"
                except OSError:
                    sz_str = "?"
                lines.append(f"  {name}  ({sz_str})")
            if len(files) > 100:
                lines.append(f"  ... and {len(files) - 100} more files")

        result_text = "\n".join(lines)
        run("set_clipboard", {"text": result_text})
        return f"DONE: {result_text[:2000]}"

    # ── find python files [and list import errors] ────────────────────────
    if re.search(r'find.*python\s+files?|list.*python\s+files?|python\s+files.*(?:error|import)', tl):
        import os

        root = _resolve_location(tl, ask_fn)
        if not root:
            return "FAILED: No location provided."

        py_files = _find_files_fast(root, ".py")

        lines = [f"Found {len(py_files)} Python files in {root}:"]
        errors = []
        if re.search(r'import|error|syntax', tl):
            import py_compile, io
            for f in py_files[:50]:  # cap at 50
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

        result_text = "\n".join(lines)
        run("set_clipboard", {"text": result_text})
        return f"DONE: {result_text[:1000]}"

    return None  # no pattern matched → fall through to LLM


# ─── Tier 2: LLM loop ────────────────────────────────────────────────────────

import ollama

_TOOLS_BLOCK = "\n".join(
    f"- {t['name']}({', '.join(f'{k}: {v}' for k, v in t['parameters'].items())}): {t['description']}"
    for t in TOOL_SCHEMAS
)

_SCREEN_LABEL = ("Current screen (screenshot attached)" if config.VISION_MODE
                 else "Current screen (OCR text)")

SYSTEM = f"""You are a desktop automation agent for Windows.

## Tools
{_TOOLS_BLOCK}

## Response — JSON ONLY, no extra text:
{{"thought": "...", "tool": "<name>", "args": {{}}}}
Done: {{"thought": "...", "tool": "done", "args": {{"result": "..."}}}}
Fail: {{"thought": "...", "tool": "failed", "args": {{"reason": "..."}}}}

## Rules
1. OCR screen state is provided — only call screenshot when you need a fresh view.
2. Prefer keyboard shortcuts: ctrl+c=copy, ctrl+v=paste, alt+f4=close.
3. After find_text_on_screen returns x/y, immediately call click with those coords.
4. For "copy from region [and paste into X]": call select_region_and_copy(paste_to="X").
5. Never repeat a tool that already failed with the same args.
6. End with tool=done when the task is complete.
"""


def _ocr_current_screen() -> str:
    try:
        from actions.ocr_engine import extract_text
        import mss
        from PIL import Image
        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[1])
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        max_w = config.SCREENSHOT_MAX_WIDTH
        if img.width > max_w:
            img = img.resize((max_w, int(img.height * max_w / img.width)), Image.LANCZOS)
        text = extract_text(img)
        return text.strip() or "(no text on screen)"
    except Exception as e:
        return f"(OCR failed: {e})"


def _llm_loop(task, on_step, confirm_fn, ask_fn, region_fn) -> str:
    history      = ActionHistory()
    bad_in_a_row = 0
    real_actions = 0
    _OBS = {"screenshot", "find_text_on_screen", "ocr_screen",
            "list_windows", "get_clipboard", "read_file", "find_file", "list_recent_files"}

    def confirm(q):
        return confirm_fn(q) if confirm_fn else input(f"[confirm] {q} yes/no: ").strip()

    shot = tool_screenshot({})
    img_b64  = shot.get("_image_b64", "")
    ocr_text = _ocr_current_screen() if not config.VISION_MODE else ""

    for step in range(1, config.MAX_STEPS + 1):
        screen_info = ocr_text if not config.VISION_MODE else "(see image)"
        user_msg = (f"Task: {task}\n\n"
                    f"History:\n{history.summary()}\n\n"
                    f"{_SCREEN_LABEL}:\n{screen_info}\n\nJSON only:")

        msg = ({"role": "user", "content": user_msg, "images": [img_b64]}
               if config.VISION_MODE else
               {"role": "user", "content": user_msg})

        try:
            resp = ollama.chat(
                model=config.OLLAMA_MODEL,
                messages=[{"role": "system", "content": SYSTEM}, msg],
                format="json",
                options={"temperature": 0.1, "num_predict": 256},
            )
        except Exception as e:
            err = str(e)
            if "connection" in err.lower() or "refused" in err.lower():
                return ("FAILED: Ollama not running.\n"
                        f"  ollama pull {config.OLLAMA_MODEL}\n  ollama serve")
            return f"FAILED: Ollama error — {err}"

        raw   = resp["message"]["content"].strip()
        clean = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()

        action = {}
        try:
            action = json.loads(clean)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", clean, re.DOTALL)
            try:
                action = json.loads(m.group()) if m else {}
            except Exception:
                pass

        tool_name = str(action.get("tool", "")).strip()
        args      = action.get("args") or {}
        thought   = action.get("thought", "")

        print(f"  [{step:02d}] {thought[:90]}{'…' if len(thought)>90 else ''}")
        print(f"        → {tool_name}({_fmt(args)})", flush=True)

        if tool_name == "done":
            if real_actions == 0:
                bad_in_a_row += 1
                history.add("(rejected)", {}, "done with no real actions — must call a tool first", False)
                if bad_in_a_row >= config.MAX_CONSECUTIVE_ERRORS:
                    return f"FAILED: Model claimed done {bad_in_a_row}x without doing anything. Last output: {raw[:200]}"
                ocr_text = _ocr_current_screen() if not config.VISION_MODE else ocr_text
                continue
            return f"DONE: {args.get('result', 'Task completed.')}"

        if tool_name == "failed":
            return f"FAILED: {args.get('reason', 'Unknown.')}"

        valid = {s["name"] for s in TOOL_SCHEMAS}
        if not tool_name or tool_name not in valid:
            bad_in_a_row += 1
            history.add("(invalid)", {}, f"unknown tool: {tool_name!r}", False)
            if bad_in_a_row >= config.MAX_CONSECUTIVE_ERRORS:
                return f"FAILED: {bad_in_a_row} bad responses. Last: {raw[:200]}"
            ocr_text = _ocr_current_screen() if not config.VISION_MODE else ocr_text
            continue

        bad_in_a_row = 0
        if tool_name not in _OBS:
            real_actions += 1

        # Block same-tool loop
        recent = history.last_n(3)
        if len(recent) >= 3 and all(r.tool == tool_name for r in recent):
            history.add("(blocked)", args, f"{tool_name} repeated 3x", False)
            bad_in_a_row += 1
            ocr_text = _ocr_current_screen() if not config.VISION_MODE else ocr_text
            continue

        result  = execute_tool(tool_name, args, confirm_fn=confirm,
                               ask_fn=ask_fn, region_fn=region_fn)
        success = result.get("success", "error" not in result)
        history.add(tool_name, args, result, success)
        if on_step:
            on_step(step, tool_name, args, result)

        time.sleep(config.STEP_PAUSE_SECS)
        if config.VISION_MODE:
            img_b64 = (result["_image_b64"] if tool_name == "screenshot" and "_image_b64" in result
                       else tool_screenshot({})["_image_b64"])
        else:
            ocr_text = _ocr_current_screen()

    return f"FAILED: Reached {config.MAX_STEPS}-step limit."


# ─── Public entry point ───────────────────────────────────────────────────────

def run_task(task: str, on_step: Callable | None = None,
             confirm_fn: Callable | None = None,
             ask_fn: Callable | None = None,
             region_fn: Callable | None = None) -> str:
    """
    Execute a task.  Tries direct pattern matching first (instant),
    falls back to the Ollama LLM loop for complex tasks.
    """
    # Tier 1 — instant, no LLM
    result = _direct_execute(task, on_step, confirm_fn, ask_fn, region_fn)
    if result is not None:
        return result

    # Tier 2 — LLM loop
    return _llm_loop(task, on_step, confirm_fn, ask_fn, region_fn)


def _fmt(args: dict) -> str:
    return ", ".join(f"{k}={repr(v)[:45]}" for k, v in args.items())
