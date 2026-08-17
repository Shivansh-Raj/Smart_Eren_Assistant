"""
Click-by-text: locates a word/phrase on screen using OCR bounding boxes and
clicks its center. This is the free/local stand-in for "vision-based UI
element detection" — it only works for elements with visible text (buttons,
links, labels), not icon-only controls. That's a known v1 limitation; a
later version can add a local vision model for icon detection without
changing how this skill is called (see core/orchestrator.py).
"""

from typing import Optional, List, Dict
import pyautogui

from actions import screen_capture, ocr_engine


def _find_best_match(words: List[Dict], target: str) -> Optional[Dict]:
    target_words = target.lower().split()
    if len(target_words) == 1:
        for w in words:
            if w["text"].lower().strip(".,:;\"'") == target_words[0]:
                return w
        # fallback: substring match
        for w in words:
            if target_words[0] in w["text"].lower():
                return w
        return None

    # Multi-word target: find a run of consecutive words that matches.
    lowered = [w["text"].lower().strip(".,:;\"'") for w in words]
    for i in range(len(lowered) - len(target_words) + 1):
        if lowered[i:i + len(target_words)] == target_words:
            run = words[i:i + len(target_words)]
            left = min(w["left"] for w in run)
            top = min(w["top"] for w in run)
            right = max(w["left"] + w["width"] for w in run)
            bottom = max(w["top"] + w["height"] for w in run)
            return {"left": left, "top": top, "width": right - left, "height": bottom - top}
    return None


def click_text_on_screen(target: str) -> bool:
    """
    Screenshot the full screen, OCR it, find `target`, click its center.
    Returns True if found and clicked, False otherwise.
    """
    image, bbox = screen_capture.capture_full_screen()
    words = ocr_engine.extract_word_boxes(image)
    match = _find_best_match(words, target)
    if not match:
        return False

    # word box coords are relative to the captured image; offset by bbox origin
    x = bbox[0] + match["left"] + match["width"] // 2
    y = bbox[1] + match["top"] + match["height"] // 2
    pyautogui.click(x, y)
    return True