"""
Central configuration for the desktop agent.
Keep all tunables here so behavior can change without touching logic.
"""

import platform
import shutil
import pathlib

# --- Platform (must come first — used below) ---
IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
IS_LINUX = platform.system() == "Linux"

# --- DPI awareness (Windows only) ---
# Must be set before any GUI or screen-capture library initializes so that
# Tkinter, mss, and pyautogui all operate in physical pixels consistently.
# Without this, Tkinter returns logical (scaled) coords while mss returns
# physical pixels, causing coordinate mismatches on high-DPI displays.
if IS_WINDOWS:
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        pass

# --- Tesseract OCR ---
# On Windows, tesseract usually isn't on PATH automatically after install.
# Set the full path here if pytesseract can't find it, e.g.:
# TESSERACT_CMD = r"D:\Documents\Tesseract\tesseract.exe"
TESSERACT_CMD = shutil.which("tesseract")

# Auto-detect the tessdata directory from the binary location.
# TESSDATA_PREFIX must point to the PARENT of the tessdata/ folder.
# e.g. if binary is at D:\Documents\Tesseract\tesseract.exe, set to D:\Documents\Tesseract
_tessdata_prefix: str | None = None
if TESSERACT_CMD:
    _tess_parent = pathlib.Path(TESSERACT_CMD).parent
    if (_tess_parent / "tessdata").is_dir():
        _tessdata_prefix = str(_tess_parent)
TESSDATA_PREFIX: str | None = _tessdata_prefix

# --- Voice input ---
VOICE_ENABLED = False  # flip to True once you've installed a Vosk model (see README)
VOSK_MODEL_PATH = "models/vosk-model-small-en-us-0.15"

# --- Timing (seconds) ---
APP_LAUNCH_WAIT = 1.2      # time to wait for an app to open before pasting
PASTE_ACTION_DELAY = 0.3   # small delay before sending Ctrl+V

# --- Overlay selection window ---
OVERLAY_BG_ALPHA = 0.25
