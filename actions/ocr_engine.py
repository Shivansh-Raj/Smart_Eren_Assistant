"""
Local, free OCR using Tesseract (via pytesseract). No network calls.

Two functions:
- extract_text: plain text extraction (for the copy/paste skill)
- extract_word_boxes: per-word text + bounding box (for click-by-text skill)
"""

import os
from typing import List, Dict
from PIL import Image
import pytesseract

import config

if config.TESSERACT_CMD:
    pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
if config.TESSDATA_PREFIX:
    os.environ.setdefault("TESSDATA_PREFIX", config.TESSDATA_PREFIX)


def extract_text(image: Image.Image) -> str:
    """Return all text found in the image, cleaned of excess whitespace."""
    raw = pytesseract.image_to_string(image)
    lines = [line.rstrip() for line in raw.splitlines()]
    # collapse 3+ blank lines down to 1 blank line, trim edges
    cleaned = []
    blank_run = 0
    for line in lines:
        if line.strip() == "":
            blank_run += 1
            if blank_run <= 1:
                cleaned.append("")
        else:
            blank_run = 0
            cleaned.append(line)
    return "\n".join(cleaned).strip()


def extract_word_boxes(image: Image.Image, min_confidence: int = 40) -> List[Dict]:
    """
    Return a list of {text, left, top, width, height, conf} for each
    recognized word, in image-local pixel coordinates.
    """
    data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
    words = []
    for i in range(len(data["text"])):
        text = data["text"][i].strip()
        conf = int(data["conf"][i]) if str(data["conf"][i]).lstrip("-").isdigit() else -1
        if text and conf >= min_confidence:
            words.append({
                "text": text,
                "left": data["left"][i],
                "top": data["top"][i],
                "width": data["width"][i],
                "height": data["height"][i],
                "conf": conf,
            })
    return words