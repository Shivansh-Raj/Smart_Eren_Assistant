"""
Application control: opening apps and pasting text into them.

Two-tier approach for opening apps, so "open any app" works without a
hardcoded list of every possible program:

1. ALIASES — known common apps mapped to their launch command. Fast,
   reliable, no guessing.
2. Generic fallback — simulate what a human does: press the Windows key,
   type the app name, press Enter. This lets the agent open essentially
   anything that has a Start Menu entry, without needing to know its exact
   executable path.
"""

import subprocess
import time
import pyautogui

import config

# Common apps -> direct launch command. Extend this freely.
ALIASES = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "terminal": "wt.exe",
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "settings": "start ms-settings:",
}


def _focus_window(name: str) -> bool:
    """
    Try to bring an already-open window whose title contains `name` to the
    foreground. Returns True if a matching window was found and focused.
    Only meaningful on Windows (pywin32 required).
    """
    try:
        import win32gui
        import win32con
        name_lower = name.lower()
        matches: list = []

        def _cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd) and name_lower in win32gui.GetWindowText(hwnd).lower():
                matches.append(hwnd)

        win32gui.EnumWindows(_cb, None)
        if matches:
            win32gui.ShowWindow(matches[0], win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(matches[0])
            return True
    except Exception:
        pass
    return False


def open_app(name: str) -> bool:
    """
    Open an application by name. Returns True if a launch attempt was made.
    Works on Windows; on macOS/Linux, only the generic fallback path differs
    (see NOTE below) — v1 targets Windows since Notepad is Windows-specific.
    """
    key = name.strip().lower()

    if not config.IS_WINDOWS:
        # NOTE: extend here for macOS (`open -a AppName`) / Linux (`xdg-open`
        # or a `.desktop` launcher search) when porting beyond Windows.
        try:
            subprocess.Popen(["xdg-open", key]) if config.IS_LINUX else subprocess.Popen(["open", "-a", key])
            return True
        except Exception:
            return False

    if key in ALIASES:
        try:
            subprocess.Popen(ALIASES[key], shell=True)
            time.sleep(config.APP_LAUNCH_WAIT)
            return True
        except Exception:
            return False

    # Generic fallback: use the Start Menu search, like a human would.
    try:
        pyautogui.press("win")
        time.sleep(0.4)
        pyautogui.write(name, interval=0.02)
        time.sleep(0.3)
        pyautogui.press("enter")
        time.sleep(config.APP_LAUNCH_WAIT)
        return True
    except Exception:
        return False


def paste_into_active_window() -> None:
    """Send Ctrl+V to whatever window currently has focus."""
    time.sleep(config.PASTE_ACTION_DELAY)
    pyautogui.hotkey("ctrl", "v")


def open_app_and_paste(name: str) -> bool:
    """Open (or focus) an app, then paste current clipboard contents into it."""
    if not open_app(name):
        return False
    # Attempt to explicitly bring the target window to focus before pasting,
    # since subprocess.Popen and the Start Menu fallback don't guarantee focus.
    if config.IS_WINDOWS:
        _focus_window(name)
    paste_into_active_window()
    return True
