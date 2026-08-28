"""
V2 configuration.
All tunables live here — nothing else needs to change for model/behaviour tweaks.
"""

# --- Ollama LLM ---
# Install Ollama from https://ollama.com, then pull a vision model:
#   ollama pull llama3.2-vision    (requires Ollama >= 0.4, ~7 GB, best)
#   ollama pull llava:13b          (works on older Ollama, ~8 GB)
#   ollama pull llava:7b           (works on older Ollama, ~4 GB)
#   ollama pull qwen2.5-vl:7b     (good alternative, ~5 GB)
#   ollama pull moondream          (1.8B, ~1 GB, fast but weaker reasoning)
OLLAMA_HOST  = "http://localhost:11434"
OLLAMA_MODEL = "llava:7b"     # best balance from available models — good JSON following
# OLLAMA_MODEL = "llava:13b"         # better quality, slower
# OLLAMA_MODEL = "moondream"         # fastest but poor JSON instruction following
# OLLAMA_MODEL = "llama3.2-vision"   # blocked by Ollama mllama bug for now

# Vision mode: True  = send screenshots as images (needs a vision model, slow on CPU)
#              False = use OCR text for screen state (faster, works with any model)
VISION_MODE = False

# --- Agent loop ---
MAX_STEPS              = 15
STEP_PAUSE_SECS        = 0.3
SCREENSHOT_MAX_WIDTH   = 768
MAX_CONSECUTIVE_ERRORS = 3   # abort if LLM produces this many bad responses in a row

# --- Terminal safety ---
# Commands whose first word is in this set run immediately.
# Anything else requires the user to confirm before execution.
SAFE_COMMAND_PREFIXES = {
    "python", "python3", "pip", "git",
    "dir", "ls", "echo", "type", "cat",
    "cd", "pwd", "where", "which",
    "node", "npm", "code",
}
TERMINAL_TIMEOUT = 30   # seconds before a command is killed

# --- File operations ---
MAX_FILE_READ_LINES  = 200
FILE_SEARCH_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "$Recycle.Bin",
                          "AppData", "Windows", "Program Files", "Program Files (x86)"}
FILE_SEARCH_MAX_DEPTH = 5    # max folder depth when searching for files
FILE_SEARCH_MAX_FILES = 200  # stop after finding this many files

# --- Location aliases (voice-friendly names → real paths) ---
# Add your own entries here. Paths can use ~ for home dir and env vars like %USERPROFILE%.
# Dynamic aliases ("my project", "desktop", etc.) are resolved at runtime — see agent.py.
LOCATION_ALIASES: dict[str, str] = {
    # Add custom project shortcuts here, e.g.:
    # "college project": r"D:\Documents\College_DTU\Smart_Eren",
    # "work":            r"C:\Users\dell\Work",
}

# --- Voice input (reuses V1 faster-whisper setup) ---
VOICE_ENABLED      = True
WHISPER_MODEL_SIZE = "base.en"
VOICE_DEVICE: int | None = None  # None = auto-detect at startup
