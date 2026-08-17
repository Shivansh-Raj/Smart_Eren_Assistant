"""
The agent's core loop: parse text -> get a list of Intents -> run each
through the skill registry -> update shared context between steps.

To add a new capability later: write a function in actions/, register it
in SKILLS below, and (if needed) add a clause pattern in core/parser.py.
Nothing else in this file needs to change.
"""

from core import parser
from core.context import SessionContext
from actions import screen_capture, ocr_engine, clipboard_utils, app_control, click_control


def skill_copy_region_to_app(intent: parser.Intent, ctx: SessionContext) -> str:
    print("Select the region to copy (click-drag, Esc to cancel)...")
    bbox = screen_capture.select_region()
    if not bbox:
        return "Selection cancelled."

    image = screen_capture.capture_region(bbox)
    text = ocr_engine.extract_text(image)
    if not text:
        return "No text was recognized in that region."

    clipboard_utils.copy_to_clipboard(text)
    ctx.last_region = bbox
    ctx.last_text = text

    app = ctx.resolve_app(intent.params.get("app"))
    if not app:
        return f"Copied {len(text)} chars to clipboard, but no target app was specified."

    ok = app_control.open_app_and_paste(app)
    ctx.last_app = app
    return f"Copied text and pasted into {app}." if ok else f"Copied text, but couldn't open {app}."


def skill_copy_region(intent: parser.Intent, ctx: SessionContext) -> str:
    print("Select the region to copy (click-drag, Esc to cancel)...")
    bbox = screen_capture.select_region()
    if not bbox:
        return "Selection cancelled."
    image = screen_capture.capture_region(bbox)
    text = ocr_engine.extract_text(image)
    if not text:
        return "No text was recognized in that region."
    clipboard_utils.copy_to_clipboard(text)
    ctx.last_region = bbox
    ctx.last_text = text
    return f"Copied {len(text)} characters to clipboard."


def skill_paste_to_app(intent: parser.Intent, ctx: SessionContext) -> str:
    app = ctx.resolve_app(intent.params.get("app"))
    if not app:
        return "No app specified and no previous app to fall back to."
    ok = app_control.open_app_and_paste(app)
    ctx.last_app = app
    return f"Pasted into {app}." if ok else f"Couldn't open {app}."


def skill_open_app(intent: parser.Intent, ctx: SessionContext) -> str:
    app = intent.params.get("app")
    ok = app_control.open_app(app)
    if ok:
        ctx.last_app = app
    return f"Opened {app}." if ok else f"Couldn't open {app}."


def skill_click_text(intent: parser.Intent, ctx: SessionContext) -> str:
    target = intent.params.get("target")
    ok = click_control.click_text_on_screen(target)
    if ok:
        ctx.last_click_target = target
    return f"Clicked '{target}'." if ok else f"Couldn't find '{target}' on screen."


def skill_unknown(intent: parser.Intent, ctx: SessionContext) -> str:
    return f"Didn't understand: \"{intent.raw}\""


SKILLS = {
    parser.COPY_REGION_TO_APP: skill_copy_region_to_app,
    parser.COPY_REGION: skill_copy_region,
    parser.PASTE_TO_APP: skill_paste_to_app,
    parser.OPEN_APP: skill_open_app,
    parser.CLICK_TEXT: skill_click_text,
    parser.UNKNOWN: skill_unknown,
}


class Agent:
    def __init__(self):
        self.context = SessionContext()

    def run(self, command: str) -> None:
        intents = parser.parse(command)
        for intent in intents:
            handler = SKILLS.get(intent.type, skill_unknown)
            result = handler(intent, self.context)
            self.context.record(intent.type, intent.params, result)
            print(f"-> {result}")