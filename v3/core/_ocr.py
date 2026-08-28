"""Internal OCR helper shared by the Planner and pipeline."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import mss
from PIL import Image
from actions import ocr_engine
import v3.config as config


def ocr_screen() -> str:
    try:
        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[1])
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        max_w = config.SCREENSHOT_MAX_WIDTH
        if img.width > max_w:
            img = img.resize((max_w, int(img.height * max_w / img.width)), Image.LANCZOS)
        return ocr_engine.extract_text(img).strip() or "(no text on screen)"
    except Exception as e:
        return f"(OCR failed: {e})"
