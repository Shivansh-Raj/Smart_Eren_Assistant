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

V2 uses a **hybrid execution engine**: common commands are handled instantly by a pattern matcher (no LLM), and only genuinely complex multi-step tasks fall back to a local LLM via Ollama. The GUI is a Tkinter desktop window with text and voice input.

No cloud APIs. No paid subscriptions. Runs entirely on your machine.

## How it works — two tiers

```
Your command
    │
    ▼
Tier 1: Pattern matcher   ──── matches? ──── instant result (no LLM)
    │ no match
    ▼
Tier 2: Ollama LLM loop   ──── ReAct: OCR screen → LLM → tool → repeat
```

**Tier 1 (instant)** handles ~80% of everyday commands with zero LLM involvement — no 30-60 second wait. Tier 2 is the fallback for tasks that need reasoning or multiple steps.

## Commands that work instantly (Tier 1)

| What you say | What happens |
|---|---|
| `copy from this region and paste into notepad` | Drag-select region → OCR → open notepad → paste |
| `copy from this area` | Drag-select → OCR → clipboard only |
| `paste into chrome` | Focus app → Ctrl+V |
| `open notepad` | Launch app by name |
| `close chrome` | Alt+F4 the window |
| `type hello world` | Types the text at cursor |
| `press ctrl+s` | Sends the keyboard shortcut |
| `click Submit` | OCR screen → find text → click its center |
| `scroll down 3` | Scroll 3 clicks at screen center |
| `screenshot` / `what's on screen` | OCR and return all visible text |
| `list open windows` | List all visible window titles |
| `list files in my project` | List folder contents with sizes |
| `show files in desktop` | Same — alias resolves to `~/Desktop` |
| `find python files in my project` | Depth-limited search, skips junk dirs |
| `find python files and list import errors` | Same + py_compile check on each file |

## Commands that use the LLM (Tier 2)

Multi-step or open-ended tasks that don't match a known pattern:

- `Open VS Code, go to recent files, and open the last project`
- `Find the error in the terminal and fix it in the editor`
- `Fill in this form and click Submit`
- Any task requiring visual reasoning or planning across multiple steps (up to 15 steps)

> **Performance note:** Each LLM step takes 30–60 seconds on CPU-only hardware (Intel integrated GPU). Keep Tier 2 tasks for when you genuinely need the reasoning loop.

## Setup

### 1. Install Ollama

Download from [https://ollama.com](https://ollama.com) and run the installer.

### 2. Pull a model

By default Ollama stores models on C drive. To use a different drive:

```powershell
# Permanent — restart terminal after
[System.Environment]::SetEnvironmentVariable("OLLAMA_MODELS", "D:\ollama-models", "User")
```

Then pull:

```
ollama pull llava:7b
ollama serve
```

### 3. Install Python dependencies

```
pip install -r requirements.txt
```

Same requirements.txt as V1, with `ollama==0.6.2` added.

### 4. Run

```
python v2/main.py
```

A Tkinter window opens. Type a command and press Enter (or Send), or click the microphone button to speak.

## Choosing a model

Change `OLLAMA_MODEL` in [v2/config.py](v2/config.py):

| Model | Size | Works? | Notes |
|---|---|---|---|
| `llava:7b` | ~4 GB | Yes — default | Best balance on CPU-only hardware |
| `llava:13b` | ~8 GB | Yes | Better reasoning, slower |
| `moondream` | ~1 GB | Partial | Fast but poor JSON instruction following |
| `llama3.2-vision` | ~7 GB | No | Blocked by Ollama mllama bug (as of 0.32.x) |

Set `VISION_MODE = False` (the default) to send OCR text instead of images — much faster on CPU since images don't get encoded and sent to the model.

## Tuning

All settings are in [v2/config.py](v2/config.py):

```python
OLLAMA_HOST            = "http://localhost:11434"
OLLAMA_MODEL           = "llava:7b"
VISION_MODE            = False       # True = send screenshots; False = OCR text (faster on CPU)
MAX_STEPS              = 15          # LLM loop step cap
STEP_PAUSE_SECS        = 0.3
SCREENSHOT_MAX_WIDTH   = 768         # resize before sending to LLM
MAX_CONSECUTIVE_ERRORS = 3           # abort if LLM keeps producing bad output
MAX_FILE_READ_LINES    = 200
FILE_SEARCH_MAX_DEPTH  = 5
FILE_SEARCH_MAX_FILES  = 200
FILE_SEARCH_SKIP_DIRS  = {".git", "node_modules", "__pycache__", "AppData", ...}
```

## Location aliases

Voice commands need short, speakable folder names. The agent resolves these at runtime — nothing hardcoded:

| What you say | Resolves to |
|---|---|
| `desktop` | `~/Desktop` |
| `documents` | `~/Documents` |
| `downloads` | `~/Downloads` |
| `my project` / `this project` | Nearest `.git` root above cwd |
| `my vs code project` | Most recently opened VS Code workspace |
| `D:\some\path` | The literal path (explicit paths take priority) |
| *(anything else)* | Dialog asks you to type the path |

Add custom aliases in `config.py → LOCATION_ALIASES`:

```python
LOCATION_ALIASES = {
    "college project": r"D:\Documents\College_DTU\Smart_Eren",
}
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
| `run_command` | Run a terminal command (safe list auto-approved; others prompt) |
| `find_file` | Recursively search for files by name pattern |
| `list_recent_files` | List recently modified files in a directory |
| `read_file` | Read the contents of a file |
| `get_clipboard` | Read the clipboard |
| `set_clipboard` | Write text to the clipboard |
| `ask_user` | Pause and ask the user a question |

## Architecture

```
v2/main.py       Tkinter GUI — chat area, Send button, Voice button, status bar
v2/agent.py      Hybrid engine: Tier 1 pattern matcher → Tier 2 Ollama LLM loop
v2/tools.py      21 tool implementations + TOOL_SCHEMAS for LLM system prompt
v2/history.py    Tracks action history to block repeated failed actions
v2/config.py     All tunables — model, step limits, file search, aliases
```

**Tier 2 LLM loop:**
1. OCR the screen (or take a screenshot if VISION_MODE=True)
2. Send task + action history + screen state to Ollama
3. LLM responds with `{"thought": "...", "tool": "...", "args": {...}}`
4. Execute the tool
5. Re-OCR the screen, repeat
6. Loop ends on `tool: "done"`, `tool: "failed"`, or after MAX_STEPS

**LLM guard rails:**
- Rejects `done` if no real action was taken yet
- Blocks any tool called 3 times in a row with the same args
- Aborts after `MAX_CONSECUTIVE_ERRORS` bad/empty responses

## Terminal safety

`run_command` checks the command against a safe-prefix whitelist:

```
python, pip, git, dir, ls, echo, type, cat, cd, pwd, where, node, npm, code
```

Anything else triggers a confirmation prompt. Extend the list in `v2/config.py → SAFE_COMMAND_PREFIXES`.

## V1 vs V2

| | V1 | V2 |
|---|---|---|
| Parser | Rule-based regex | Hybrid: instant pattern matcher + LLM fallback |
| Task complexity | Single commands | Multi-step goals (Tier 2) |
| Screen understanding | OCR text only | OCR text (default) or full vision screenshots |
| Click targeting | By visible text | By text or visual position |
| File/terminal access | No | Yes (with safety checks) |
| Planning | None | ReAct loop with history (Tier 2 only) |
| LLM required | No | Only for complex tasks |
| UI | Terminal loop | Tkinter GUI with voice support |
| Entry point | `python main.py` | `python v2/main.py` |
