"""
Lets the user drag-select a screen region with the mouse, and captures it.

Uses Tkinter for the overlay (built into Python, no extra install) and mss
for the actual pixel capture (fast, cross-platform, free).
"""

import tkinter as tk
from typing import Tuple, Optional
import mss
from PIL import Image

import config


def select_region() -> Optional[Tuple[int, int, int, int]]:
    """
    Opens a fullscreen transparent overlay. User click-drags a rectangle.
    Returns (x1, y1, x2, y2) in screen coordinates, or None if cancelled (Esc).
    """
    result = {}

    root = tk.Tk()
    root.attributes("-fullscreen", True)
    root.attributes("-alpha", config.OVERLAY_BG_ALPHA)
    root.attributes("-topmost", True)
    root.configure(bg="gray")
    root.config(cursor="crosshair")

    canvas = tk.Canvas(root, bg="gray", highlightthickness=0)
    canvas.pack(fill="both", expand=True)

    start = {"x": 0, "y": 0}
    rect_id = {"id": None}

    def on_press(event):
        start["x"], start["y"] = event.x, event.y
        rect_id["id"] = canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline="red", width=2
        )

    def on_drag(event):
        if rect_id["id"] is not None:
            canvas.coords(rect_id["id"], start["x"], start["y"], event.x, event.y)

    def on_release(event):
        x1, y1 = start["x"], start["y"]
        x2, y2 = event.x, event.y
        result["bbox"] = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        root.destroy()

    def on_escape(event):
        root.destroy()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    root.bind("<Escape>", on_escape)

    root.mainloop()

    bbox = result.get("bbox")
    if not bbox or bbox[2] - bbox[0] < 3 or bbox[3] - bbox[1] < 3:
        return None  # cancelled or too small to be intentional
    return bbox


def capture_region(bbox: Tuple[int, int, int, int]) -> Image.Image:
    """Grab pixels within bbox=(x1,y1,x2,y2) and return a PIL Image."""
    x1, y1, x2, y2 = bbox
    monitor = {"left": x1, "top": y1, "width": x2 - x1, "height": y2 - y1}
    with mss.mss() as sct:
        shot = sct.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_full_screen() -> Tuple[Image.Image, Tuple[int, int, int, int]]:
    """Grab the entire primary screen. Returns (image, bbox_used)."""
    with mss.mss() as sct:
        monitor = sct.monitors[1]  # index 0 is "all monitors combined"
        shot = sct.grab(monitor)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        bbox = (monitor["left"], monitor["top"],
                monitor["left"] + monitor["width"], monitor["top"] + monitor["height"])
        return img, bbox