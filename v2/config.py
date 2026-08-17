"""
V2 configuration.
All tunables live here — nothing else needs to change for model/behaviour tweaks.
"""

# --- Ollama LLM ---
# Install Ollama from https://ollama.com, then pull a vision model:
#   ollama pull llama3.2-vision    (11B, ~7 GB, best for this use-case)
#   ollama pull qwen2.5-vl:7b     (7B, ~5 GB, good alternative)
#   ollama pull moondream          (1.8B, ~1 GB, fast but weaker reasoning)
OLLAMA_HOST  = "http://localhost:11434"
OLLAMA_MODEL = "llama3.2-vision"

# --- Agent loop ---
MAX_STEPS            = 25     # hard cap on tool calls per task
STEP_PAUSE_SECS      = 0.4   # wait after each action (lets UIs render)
SCREENSHOT_MAX_WIDTH = 1280  # resize screenshots before sending to LLM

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
FILE_SEARCH_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "$Recycle.Bin"}

# --- Voice input (reuses V1 faster-whisper setup) ---
VOICE_ENABLED      = True
WHISPER_MODEL_SIZE = "base.en"
VOICE_DEVICE: int | None = None  # None = auto-detect at startup
