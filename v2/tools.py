"""
All V2 tool implementations and their JSON schemas.

Each tool_* function receives a dict of args and returns a dict result.
execute_tool() is the single dispatch point used by the agent.
"""

import os
import sys
import io
import base64
import json
import time
import subprocess
import fnmatch
from pathlib import Path
from datetime import datetime
from typing import Any, Callable

import pyautogui
import mss
from PIL import Image

# Reach V1 actions from the v2/ subdirectory
sys.path.insert(0, str(Path(__file__).parent.parent))
from actions import ocr_engine, clipboard_utils, app_control
import v2.config as config

pyautogui.FAILSAFE = True   # move mouse to top-left corner to abort any action
pyautogui.PAUSE    = 0.05


# ─── Screen helpers ───────────────────────────────────────────────────────────

def _capture_screen() -> Image.Image:
    with mss.mss() as sct:
        m = sct.monitors[1]
        shot = sct.grab(m)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def _img_to_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return base64.standard_b64encode(buf.getvalue()).decode()


def _resize(img: Image.Image, max_width: int = config.SCREENSHOT_MAX_WIDTH) -> tuple[Image.Image, float]:
    if img.width <= max_width:
        return img, 1.0
    scale = max_width / img.width
    return img.resize((max_width, int(img.height * scale)), Image.LANCZOS), scale


# ─── Tools ───────────────────────────────────────────────────────────────────

def tool_screenshot(args: dict) -> dict:
    """Capture the current screen and return it as a base64 PNG."""
    img = _capture_screen()
    scaled, scale = _resize(img)
    return {
        "_image_b64": _img_to_b64(scaled),
        "width": scaled.width,
        "height": scaled.height,
        "scale": round(scale, 4),
        "note": "Use find_text_on_screen for precise click coords — those are always full-resolution.",
    }


def tool_find_text_on_screen(args: dict) -> dict:
    """OCR the full screen and return screen coordinates of the requested text."""
    target = args["text"].strip()
    img = _capture_screen()
    words = ocr_engine.extract_word_boxes(img, min_confidence=30)

    target_tokens = target.lower().split()

    if len(target_tokens) == 1:
        tok = target_tokens[0]
        # exact match first, then substring
        for w in words:
            if w["text"].lower().strip(".,;:\"'()") == tok:
                return {"found": True, "x": w["left"] + w["width"] // 2,
                        "y": w["top"] + w["height"] // 2, "matched": w["text"]}
        for w in words:
            if tok in w["text"].lower():
                return {"found": True, "x": w["left"] + w["width"] // 2,
                        "y": w["top"] + w["height"] // 2, "matched": w["text"]}
        return {"found": False, "text": target}

    # Multi-word: find a consecutive run
    lowered = [w["text"].lower().strip(".,;:\"'()") for w in words]
    for i in range(len(lowered) - len(target_tokens) + 1):
        if lowered[i: i + len(target_tokens)] == target_tokens:
            run = words[i: i + len(target_tokens)]
            left   = min(w["left"] for w in run)
            top    = min(w["top"]  for w in run)
            right  = max(w["left"] + w["width"]  for w in run)
            bottom = max(w["top"]  + w["height"] for w in run)
            return {"found": True, "x": (left + right) // 2,
                    "y": (top + bottom) // 2, "matched": target}
    return {"found": False, "text": target}


def tool_ocr_screen(args: dict) -> dict:
    """Extract all visible text from the screen as plain text."""
    img = _capture_screen()
    return {"text": ocr_engine.extract_text(img)}


def tool_click(args: dict) -> dict:
    x, y   = int(args["x"]), int(args["y"])
    button = args.get("button", "left")
    pyautogui.click(x, y, button=button)
    time.sleep(0.25)
    return {"success": True, "action": f"{button}-clicked ({x}, {y})"}


def tool_double_click(args: dict) -> dict:
    x, y = int(args["x"]), int(args["y"])
    pyautogui.doubleClick(x, y)
    time.sleep(0.25)
    return {"success": True, "action": f"double-clicked ({x}, {y})"}


def tool_right_click(args: dict) -> dict:
    x, y = int(args["x"]), int(args["y"])
    pyautogui.rightClick(x, y)
    time.sleep(0.25)
    return {"success": True, "action": f"right-clicked ({x}, {y})"}


def tool_scroll(args: dict) -> dict:
    x, y      = int(args["x"]), int(args["y"])
    direction = args.get("direction", "down")
    clicks    = int(args.get("clicks", 3))
    amount    = clicks if direction in ("up", "right") else -clicks
    if direction in ("up", "down"):
        pyautogui.scroll(amount, x=x, y=y)
    else:
        pyautogui.hscroll(amount, x=x, y=y)
    return {"success": True, "action": f"scrolled {direction} {clicks}x at ({x},{y})"}


def tool_move_mouse(args: dict) -> dict:
    x, y = int(args["x"]), int(args["y"])
    pyautogui.moveTo(x, y, duration=0.2)
    return {"success": True}


def tool_drag(args: dict) -> dict:
    fx, fy = int(args["from_x"]), int(args["from_y"])
    tx, ty = int(args["to_x"]),   int(args["to_y"])
    pyautogui.mouseDown(fx, fy, button="left")
    time.sleep(0.1)
    pyautogui.moveTo(tx, ty, duration=0.4)
    pyautogui.mouseUp(button="left")
    return {"success": True, "action": f"dragged ({fx},{fy}) → ({tx},{ty})"}


def tool_type_text(args: dict) -> dict:
    text     = args["text"]
    interval = float(args.get("interval", 0.02))
    pyautogui.write(text, interval=interval)
    return {"success": True, "typed": text}


def tool_key_press(args: dict) -> dict:
    keys  = args["keys"].lower().strip()
    parts = [k.strip() for k in keys.split("+")]
    if len(parts) == 1:
        pyautogui.press(parts[0])
    else:
        pyautogui.hotkey(*parts)
    time.sleep(0.1)
    return {"success": True, "pressed": keys}


def tool_open_application(args: dict) -> dict:
    name = args["name"]
    ok   = app_control.open_app(name)
    return {"success": ok, "app": name}


def tool_focus_window(args: dict) -> dict:
    title = args["title"]
    ok    = app_control._focus_window(title)
    return {"success": ok, "window": title}


def tool_list_windows(args: dict) -> dict:
    try:
        import win32gui
        titles: list[str] = []
        def _cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                t = win32gui.GetWindowText(hwnd).strip()
                if t:
                    titles.append(t)
        win32gui.EnumWindows(_cb, None)
        return {"windows": titles[:40]}
    except Exception as e:
        return {"error": str(e), "windows": []}


def tool_run_command(args: dict, confirm_fn: Callable | None = None) -> dict:
    cmd     = args["command"].strip()
    timeout = int(args.get("timeout", config.TERMINAL_TIMEOUT))

    first = cmd.split()[0].lower().rstrip(".exe")
    if first not in config.SAFE_COMMAND_PREFIXES:
        if confirm_fn:
            ans = confirm_fn(f"Run shell command: {cmd!r} ?")
            if ans.lower() not in ("yes", "y"):
                return {"success": False, "skipped": True, "reason": "User declined."}
        else:
            return {"success": False, "reason": f"Command '{first}' not in safe list and no confirm fn."}

    try:
        proc = subprocess.run(
            cmd, shell=True, capture_output=True, text=True,
            timeout=timeout, cwd=os.path.expanduser("~"),
        )
        return {
            "success":    proc.returncode == 0,
            "stdout":     proc.stdout[:3000],
            "stderr":     proc.stderr[:1000],
            "returncode": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"Timed out after {timeout}s"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def tool_find_file(args: dict) -> dict:
    pattern  = args["name"]
    root     = Path(args.get("directory", Path.home()))
    skip     = config.FILE_SEARCH_SKIP_DIRS
    matches: list[str] = []
    try:
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip]
            for fn in files:
                if fnmatch.fnmatch(fn.lower(), f"*{pattern.lower()}*"):
                    matches.append(str(Path(dirpath) / fn))
                    if len(matches) >= 20:
                        return {"files": matches, "truncated": True}
    except PermissionError:
        pass
    return {"files": matches, "truncated": False}


def tool_list_recent_files(args: dict) -> dict:
    root       = Path(args.get("directory", Path.home()))
    days       = int(args.get("days", 7))
    extensions = args.get("extensions", [])
    cutoff     = datetime.now().timestamp() - days * 86400
    skip       = config.FILE_SEARCH_SKIP_DIRS
    results: list[dict] = []
    try:
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip]
            for fn in files:
                if extensions and not any(fn.endswith(e) for e in extensions):
                    continue
                fp = Path(dirpath) / fn
                try:
                    mtime = fp.stat().st_mtime
                    if mtime >= cutoff:
                        results.append({
                            "path":     str(fp),
                            "modified": datetime.fromtimestamp(mtime).isoformat(),
                        })
                except OSError:
                    pass
    except PermissionError:
        pass
    results.sort(key=lambda r: r["modified"], reverse=True)
    return {"files": results[:30]}


def tool_read_file(args: dict) -> dict:
    path      = Path(args["path"])
    max_lines = int(args.get("max_lines", config.MAX_FILE_READ_LINES))
    try:
        lines = path.read_text(errors="replace").splitlines()
        total = len(lines)
        return {
            "content":   "\n".join(lines[:max_lines]),
            "total_lines": total,
            "truncated": total > max_lines,
        }
    except Exception as e:
        return {"error": str(e)}


def tool_get_clipboard(args: dict) -> dict:
    return {"text": clipboard_utils.read_clipboard()}


def tool_set_clipboard(args: dict) -> dict:
    clipboard_utils.copy_to_clipboard(args["text"])
    return {"success": True}


def tool_ask_user(args: dict, ask_fn=None) -> dict:
    question = args["question"]
    if ask_fn:
        answer = ask_fn(question)
    else:
        print(f"\n[Agent asks] {question}")
        answer = input("Your answer: ").strip()
    return {"answer": answer or ""}


def tool_select_region_and_copy(args: dict, region_fn=None) -> dict:
    """
    Let the user drag to select a region, OCR it, copy to clipboard.
    If paste_to is given, also open/focus that app and paste with Ctrl+V.
    """
    paste_to = args.get("paste_to", "").strip()

    # 1. Get the region result (either via GUI callback or direct Tkinter)
    if region_fn:
        result = region_fn()
    else:
        try:
            from actions.screen_capture import select_region, capture_region
            region = select_region()
            if region is None:
                return {"success": False, "error": "User cancelled"}
            img  = capture_region(region)
            text = ocr_engine.extract_text(img).strip()
            if not text:
                return {"success": False, "error": "No text found in region"}
            clipboard_utils.copy_to_clipboard(text)
            result = {"success": True, "text": text, "chars": len(text)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    if not result.get("success"):
        return result

    # 2. Optionally open/focus target app and paste
    if paste_to:
        try:
            app_control.open_app_and_paste(paste_to)
            result["pasted_to"] = paste_to
        except Exception as e:
            result["paste_error"] = str(e)

    return result


# ─── Dispatch table ───────────────────────────────────────────────────────────

_REGISTRY: dict[str, Any] = {
    "screenshot":           tool_screenshot,
    "find_text_on_screen":  tool_find_text_on_screen,
    "ocr_screen":           tool_ocr_screen,
    "click":                tool_click,
    "double_click":         tool_double_click,
    "right_click":          tool_right_click,
    "scroll":               tool_scroll,
    "move_mouse":           tool_move_mouse,
    "drag":                 tool_drag,
    "type_text":            tool_type_text,
    "key_press":            tool_key_press,
    "open_application":     tool_open_application,
    "focus_window":         tool_focus_window,
    "list_windows":         tool_list_windows,
    "run_command":          tool_run_command,
    "find_file":            tool_find_file,
    "list_recent_files":    tool_list_recent_files,
    "read_file":            tool_read_file,
    "get_clipboard":              tool_get_clipboard,
    "set_clipboard":              tool_set_clipboard,
    "ask_user":                   tool_ask_user,
    "select_region_and_copy":     tool_select_region_and_copy,
}


def execute_tool(name: str, args: dict,
                 confirm_fn: Callable | None = None,
                 ask_fn: Callable | None = None,
                 region_fn: Callable | None = None) -> dict:
    fn = _REGISTRY.get(name)
    if fn is None:
        return {"error": f"Unknown tool: {name!r}"}
    if name == "run_command":
        return fn(args, confirm_fn=confirm_fn)
    if name == "ask_user":
        return fn(args, ask_fn=ask_fn)
    if name == "select_region_and_copy":
        return fn(args, region_fn=region_fn)
    return fn(args)


# ─── Tool schemas (shown to the LLM in the system prompt) ────────────────────

TOOL_SCHEMAS = [
    {
        "name": "screenshot",
        "description": "Capture the current screen. Always call this first and after important actions to observe state.",
        "parameters": {},
    },
    {
        "name": "find_text_on_screen",
        "description": "OCR the screen to find text and return its exact screen coordinates. Use this to get reliable click coordinates for buttons, links, or any visible text.",
        "parameters": {"text": "string — text or label to find"},
    },
    {
        "name": "ocr_screen",
        "description": "Extract all visible text from the screen as plain text. Use to read error messages, terminal output, or file contents shown on screen.",
        "parameters": {},
    },
    {
        "name": "click",
        "description": "Left-click (or right/middle-click) at screen pixel coordinates.",
        "parameters": {
            "x": "integer — screen X coordinate",
            "y": "integer — screen Y coordinate",
            "button": "string — 'left' (default), 'right', or 'middle'",
        },
    },
    {
        "name": "double_click",
        "description": "Double-click at screen coordinates. Use to open files, select words, or activate items.",
        "parameters": {"x": "integer", "y": "integer"},
    },
    {
        "name": "right_click",
        "description": "Right-click to open a context menu.",
        "parameters": {"x": "integer", "y": "integer"},
    },
    {
        "name": "scroll",
        "description": "Scroll at a screen position.",
        "parameters": {
            "x": "integer", "y": "integer",
            "direction": "string — 'up', 'down', 'left', 'right'",
            "clicks": "integer — scroll steps (default 3)",
        },
    },
    {
        "name": "move_mouse",
        "description": "Move the mouse to a position without clicking. Use to hover and reveal tooltips or menus.",
        "parameters": {"x": "integer", "y": "integer"},
    },
    {
        "name": "drag",
        "description": "Click and drag from one position to another (e.g. to move a window or select a range).",
        "parameters": {
            "from_x": "integer", "from_y": "integer",
            "to_x": "integer",   "to_y": "integer",
        },
    },
    {
        "name": "type_text",
        "description": "Type text as keyboard input. Click the target field first.",
        "parameters": {
            "text":     "string — text to type",
            "interval": "float — delay between keystrokes in seconds (default 0.02)",
        },
    },
    {
        "name": "key_press",
        "description": "Press a key or shortcut. Examples: 'enter', 'ctrl+c', 'alt+tab', 'ctrl+shift+t', 'f5', 'escape', 'ctrl+shift+p'.",
        "parameters": {"keys": "string — key or combo, e.g. 'ctrl+s'"},
    },
    {
        "name": "open_application",
        "description": "Open an application by name. Works with known apps and anything in the Start Menu.",
        "parameters": {"name": "string — app name, e.g. 'vscode', 'chrome', 'notepad'"},
    },
    {
        "name": "focus_window",
        "description": "Bring a window to the foreground by searching its title.",
        "parameters": {"title": "string — partial window title"},
    },
    {
        "name": "list_windows",
        "description": "List all currently open windows and their titles.",
        "parameters": {},
    },
    {
        "name": "run_command",
        "description": "Run a shell command and capture its output. Safe commands (python, pip, git, dir…) run immediately; others require user confirmation.",
        "parameters": {
            "command": "string — shell command to run",
            "timeout": "integer — max seconds to wait (default 30)",
        },
    },
    {
        "name": "find_file",
        "description": "Search for files by name pattern.",
        "parameters": {
            "name":      "string — filename pattern to search",
            "directory": "string — root to search from (default: home directory)",
        },
    },
    {
        "name": "list_recent_files",
        "description": "List recently modified files in a directory.",
        "parameters": {
            "directory":  "string — directory to search (default: home)",
            "days":       "integer — how many days back (default 7)",
            "extensions": "list of strings — filter by extension, e.g. [\".py\"]",
        },
    },
    {
        "name": "read_file",
        "description": "Read the contents of a file from disk.",
        "parameters": {
            "path":      "string — full file path",
            "max_lines": "integer — max lines to return (default 200)",
        },
    },
    {
        "name": "get_clipboard",
        "description": "Read the current clipboard text.",
        "parameters": {},
    },
    {
        "name": "set_clipboard",
        "description": "Write text to the clipboard.",
        "parameters": {"text": "string"},
    },
    {
        "name": "ask_user",
        "description": "Ask the user a question and wait for a response. Always call this before any destructive, irreversible, or ambiguous action.",
        "parameters": {"question": "string — the question to ask"},
    },
    {
        "name": "select_region_and_copy",
        "description": "Let the user drag-select a screen region, OCR it, and copy the text to clipboard. If paste_to is provided, also opens/focuses that app and pastes immediately. Use for any 'copy from region' request — pass paste_to when the user also says 'paste into [app]'.",
        "parameters": {
            "paste_to": "string — app name to paste into after copying, e.g. 'notepad'. Leave empty to only copy.",
        },
    },
]
