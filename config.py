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
    _tessdata_dir = pathlib.Path(TESSERACT_CMD).parent / "tessdata"
    if _tessdata_dir.is_dir():
        _tessdata_prefix = str(_tessdata_dir)  # must point TO tessdata/, not its parent
TESSDATA_PREFIX: str | None = _tessdata_prefix

# --- Voice input ---
VOICE_ENABLED = True  # faster-whisper downloads its model automatically on first use

# Whisper model size. Larger = more accurate but slower to load and transcribe.
#   tiny.en  (~39 MB)  — fastest, lowest accuracy
#   base.en  (~74 MB)  — good balance for command recognition  ← default
#   small.en (~244 MB) — noticeably better, still runs on CPU
#   medium.en (~769 MB)— near-perfect, heavier
WHISPER_MODEL_SIZE = "base.en"

# Input device index for PyAudio capture.
# None = auto-detect at startup by measuring live signal across all real mics.
# Override with an int (e.g. VOICE_DEVICE = 11) to skip auto-detection.
VOICE_DEVICE: int | None = None

# --- Timing (seconds) ---
APP_LAUNCH_WAIT = 1.2      # time to wait for an app to open before pasting
PASTE_ACTION_DELAY = 0.3   # small delay before sending Ctrl+V

# --- Overlay selection window ---
OVERLAY_BG_ALPHA = 0.25
