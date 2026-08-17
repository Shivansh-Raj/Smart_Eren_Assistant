# Local Desktop Agent — v1

Fully local/free. No paid AI or cloud vision API. Targets **Windows** — porting to macOS/Linux mainly touches `actions/app_control.py`.

## What it can do

| Command example | What happens |
|---|---|
| `copy the text from this area and paste it into notepad` | Drag-select a screen region → OCR → paste into any app |
| `copy the text from this area` | Drag-select → OCR → clipboard only |
| `paste into notepad` | Paste current clipboard into a named app |
| `open chrome` | Launch any app by name (alias list or Start Menu fallback) |
| `click next` | OCR the full screen, find the word, click its center |
| `click the Submit button` | Multi-word click target |
| `click next and copy the text into notepad` | Compound command — both steps run in order |
| Follow-up commands | Session context carries over — omit the app name and it reuses the last one |

All commands work via text input. Voice input is also supported (see below).

## Setup

### 1. Install Tesseract OCR

Download the Windows installer from https://github.com/UB-Mannheim/tesseract/wiki and install it.

`config.py` auto-detects the binary and tessdata directory if Tesseract is on your PATH. If it isn't, set the path manually:

```python
# config.py
TESSERACT_CMD = r"D:\Documents\Tesseract\tesseract.exe"
```

### 2. Install Python dependencies

```
pip install -r requirements.txt
```

### 3. Run

```
python main.py
```

## Voice input (built-in, offline)

Voice is enabled by default and uses **faster-whisper** (`base.en` model, ~74 MB). The model is downloaded automatically on first run — no manual setup needed.

**On startup**, the agent asks you to speak for ~2 seconds to identify the active microphone. It measures live signal across all real input devices and picks the one your voice is loudest on — so it works regardless of how many microphones Windows lists.

### Tuning accuracy vs. speed

Change `WHISPER_MODEL_SIZE` in `config.py`:

| Value | Size | Notes |
|---|---|---|
| `tiny.en` | ~39 MB | Fastest, lowest accuracy |
| `base.en` | ~74 MB | Default — good for clear commands |
| `small.en` | ~244 MB | Noticeably better, still runs on CPU |
| `medium.en` | ~769 MB | Near-perfect, heavier |

### Forcing a specific microphone

If auto-detection picks the wrong device, set a fixed index in `config.py`:

```python
VOICE_DEVICE = 11  # index from the device list printed at startup
```

## Architecture

```
main.py                   entry point — text or voice input loop
core/parser.py            text → list[Intent]    (rule-based; swap for local LLM later)
core/context.py           SessionContext         (remembers last app / region / text)
core/orchestrator.py      Intent → skill fn      (SKILLS registry — add capabilities here)
actions/screen_capture.py region select + capture (mss + Tkinter)
actions/ocr_engine.py     Tesseract text + word-boxes
actions/clipboard_utils.py clipboard read/write
actions/app_control.py    open apps, focus window, paste
actions/click_control.py  click UI elements by visible text
```

**Adding a new capability** — the only rule is that every skill is a plain function `(intent, context) -> str` registered in `SKILLS` in `core/orchestrator.py`:

1. Write the action in `actions/`.
2. Add an intent constant + regex clause in `core/parser.py`.
3. Register it in `SKILLS`.

`main.py` and the orchestrator loop need no changes.

## Known limitations

- **Click-by-text only** — icon-only buttons require a vision model (see V2).
- **Single monitor** — `screen_capture.capture_full_screen` uses `sct.monitors[1]`.
- **No undo** — clicks and pastes are real; test on non-destructive screens first.
- **Regex parser** — oddly phrased commands may not match. This is the intended seam for swapping in a local LLM (see V2).
- **Voice accuracy** depends on mic quality and ambient noise. Use `small.en` or `medium.en` for better results in noisy environments.

---

# Local Desktop Agent — v2

V2 replaces the rule-based parser with a **local vision LLM** (Ollama) that can see the screen and plan multi-step tasks. You describe a goal in plain language; the agent autonomously screenshots, reasons, acts, and verifies in a loop until done.

No cloud APIs. No paid subscriptions. Runs entirely on your machine.

## What V2 can do

| Example task | What happens |
|---|---|
| `Open VS Code and run my latest Python file` | Finds VS Code, opens it, navigates to recent files, opens terminal, runs |
| `Search for "meeting notes" in my Documents folder` | Searches the filesystem, opens results |
| `Fill in the form at [URL] with my name and email` | Opens browser, finds fields by text, types values |
| `Find all Python files in my project and list any import errors` | Reads files, runs them, reports errors |
| `Take a screenshot and tell me what app is in focus` | Screenshot → OCR/analysis → answer |
| `Copy the text from the error dialog and save it to a file` | Finds dialog, OCR's text, creates file |
| Any multi-step desktop task | Plan → act → verify, up to 25 steps |

V2 also supports all V1 voice and text input modes.

## Setup

### 1. Install Ollama

Download from [https://ollama.com](https://ollama.com) and run the installer.

### 2. Pull a vision model

By default Ollama stores models on C drive. To download to a different drive, set `OLLAMA_MODELS` first:

```powershell
# One-time (current session only)
$env:OLLAMA_MODELS = "D:\ollama-models"

# Permanent (survives reboots) — then restart your terminal
[System.Environment]::SetEnvironmentVariable("OLLAMA_MODELS", "D:\ollama-models", "User")
```

Then pull the model (~7 GB):

```
ollama pull llama3.2-vision
ollama serve
```

`llama3.2-vision` is the recommended model. See the table below for alternatives.

### 3. Install Python dependencies

```
pip install -r requirements.txt
```

Same requirements.txt as V1, with `ollama==0.6.2` added.

### 4. Run

```
python v2/main.py
```

## Choosing a model

Change `OLLAMA_MODEL` in [v2/config.py](v2/config.py):

| Model | Size | Notes |
|---|---|---|
| `llama3.2-vision` | ~7 GB | Default — strong reasoning, full vision |
| `llava:13b` | ~8 GB | Alternative vision model |
| `llava:7b` | ~4 GB | Lighter, less accurate |
| `minicpm-v` | ~5 GB | Fast, handles dense UIs |

Any Ollama model with vision support works. Pull with `ollama pull <model-name>`.

## Tuning

All settings are in [v2/config.py](v2/config.py):

```python
OLLAMA_HOST          = "http://localhost:11434"
OLLAMA_MODEL         = "llama3.2-vision"
MAX_STEPS            = 25          # max actions per task
STEP_PAUSE_SECS      = 0.4         # delay between actions
SCREENSHOT_MAX_WIDTH = 1280        # resize screenshots before sending to LLM
MAX_FILE_READ_LINES  = 200         # max lines read per file
```

## Available tools (21)

| Tool | What it does |
|---|---|
| `screenshot` | Capture the current screen |
| `find_text_on_screen` | OCR the screen and return pixel coordinates of a text string |
| `ocr_screen` | Return all visible text on screen |
| `click` | Click at coordinates or text label |
| `double_click` | Double-click a target |
| `right_click` | Right-click a target |
| `scroll` | Scroll up/down at a position |
| `move_mouse` | Move without clicking |
| `drag` | Click-drag from one point to another |
| `type_text` | Type a string (with optional Enter) |
| `key_press` | Send a keyboard shortcut (e.g. `ctrl+c`) |
| `open_application` | Launch an application by name |
| `focus_window` | Bring a window to the foreground |
| `list_windows` | List all visible window titles |
| `run_command` | Run a terminal command (safe commands auto-approved; others prompt) |
| `find_file` | Recursively search for files by name pattern |
| `list_recent_files` | List recently modified files in a directory |
| `read_file` | Read the contents of a file |
| `get_clipboard` | Read the clipboard |
| `set_clipboard` | Write text to the clipboard |
| `ask_user` | Pause and ask the user a question (used before destructive actions) |

## Architecture

```
v2/main.py       entry point — voice/text input, prints progress
v2/agent.py      ReAct loop — LLM → JSON → tool → screenshot → repeat
v2/tools.py      21 tool implementations + TOOL_SCHEMAS for the system prompt
v2/history.py    tracks action history to prevent repeating failed actions
v2/config.py     Ollama host/model, step limits, file/command safety settings
```

**How the loop works:**
1. Take a screenshot of the current screen
2. Send screenshot + task + action history to Ollama
3. LLM responds with `{"thought": "...", "tool": "...", "args": {...}}`
4. Execute the tool
5. Take a new screenshot to verify the result
6. Repeat until LLM signals `tool: "done"` or `tool: "failed"`, or MAX_STEPS is reached

## Terminal safety

`run_command` checks the command against a safe-prefix whitelist before executing:

```
python, pip, git, dir, ls, echo, type, cat, cd, pwd, where, node, npm, code
```

Any command not on the list triggers a confirmation prompt. You can extend the whitelist in `v2/config.py → SAFE_COMMAND_PREFIXES`.

## V1 vs V2

| | V1 | V2 |
|---|---|---|
| Parser | Rule-based regex | Local vision LLM (Ollama) |
| Task complexity | Single commands | Multi-step goals |
| Screen understanding | OCR text only | Full visual (screenshots + OCR) |
| Click targeting | By visible text | By text or visual position |
| File/terminal access | No | Yes (with safety checks) |
| Planning | None | ReAct loop with history |
| LLM required | No | Yes (Ollama, local, free) |
| Entry point | `python main.py` | `python v2/main.py` |
