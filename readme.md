# Local Desktop Agent — v1

Fully local/free. No paid AI or cloud vision API. Targets **Windows** (Notepad,
Start Menu search) — porting to macOS/Linux mainly touches `actions/app_control.py`.

## What it can do (v1)
- "copy the text from this area and paste it into notepad" — select a region, OCR it, paste into any app
- "open chrome" / "open <anything with a Start Menu entry>"
- "click next" — finds visible text on screen and clicks it
- Compound/follow-up commands: "click next and copy the text into notepad"
- Context carries over between commands in the same session (e.g. omit the app name on a follow-up and it reuses the last one)

## Setup

1. **Install Tesseract OCR (the engine itself, not just the Python wrapper):**
   Download from https://github.com/UB-Mannheim/tesseract/wiki (Windows installer).
   Note the install path — default is `C:\Program Files\Tesseract-OCR\tesseract.exe`.
   If it's not on your PATH, set it in `config.py`:
   ```python
   TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
   ```

2. **Install Python dependencies:**
   ```
   pip install -r requirements.txt
   ```

3. **Run:**
   ```
   python main.py
   ```

## Optional: offline voice input
1. Download a Vosk model (e.g. `vosk-model-small-en-us-0.15`, ~40MB) from
   https://alphacephei.com/vosk/models
2. Unzip it into `models/` in this project.
3. In `config.py`, set `VOICE_ENABLED = True`.

## Architecture (why it's built this way)

```
main.py                  entry point / input loop (text or voice)
core/parser.py            text -> list[Intent]   (rule-based now; swap for local LLM later)
core/context.py            SessionContext          (remembers last app/region/text for follow-ups)
core/orchestrator.py      Intent -> skill function  (the registry — add new capabilities here)
actions/screen_capture.py region select + capture (mss + Tkinter)
actions/ocr_engine.py     Tesseract text + word-boxes
actions/clipboard_utils.py clipboard read/write
actions/app_control.py    open apps, paste into active window
actions/click_control.py  click UI text via OCR boxes
```

**The one design rule that makes this extensible:** every capability is a
plain function `(intent, context) -> result_string` registered in the
`SKILLS` dict in `core/orchestrator.py`. To add a new capability (e.g.
"type this text", "scroll down", "drag file to folder"):
1. Write the action function in `actions/`.
2. Add an intent constant + a clause-matching rule in `core/parser.py`.
3. Register it in `SKILLS`.

Nothing else changes — `main.py` and the orchestrator's `run()` loop are
already generic.

## Known v1 limitations
- **Click-by-text only works on elements with visible text.** Icon-only
  buttons need a vision model — that's a deliberate v2 upgrade, not a bug.
- **Single monitor** capture by default (`sct.monitors[1]`); multi-monitor
  support is a small change in `screen_capture.capture_full_screen`.
- **No undo.** Clicking/typing actions are real — test on non-destructive
  screens first.
- Parser is regex-based, so oddly-phrased commands may not match. This is
  the intended seam for swapping in a local LLM (e.g. Ollama) later without
  touching anything downstream of `core/parser.py`.