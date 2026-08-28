"""
V3 configuration — all tunables live here.
"""

import os as _os
from pathlib import Path as _Path

# Load .env from repo root (no python-dotenv dependency)
def _load_env():
    env_file = _Path(__file__).parent.parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                _os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

_load_env()

# ── Groq (Planner — cloud, fast) ─────────────────────────────────────────────
# Used for generating step plans. Groq LPU hardware gives ~500 tok/s vs
# 2-8 tok/s locally, cutting plan generation from 5 min to ~2 seconds.
# API key is read from GROQ_API_KEY env var (set in .env at repo root).
GROQ_PLANNER_MODEL = "groq/compound-mini"   # fastest available on free tier (~2s)

# ── Ollama (local — OCR / vision / ReAct fallback) ───────────────────────────
OLLAMA_HOST  = "http://localhost:11434"
OLLAMA_MODEL = "llava:7b"   # used only when VISION_MODE=True or ReAct fallback
VISION_MODE  = False         # False = OCR text (faster on CPU), True = send screenshots

# L4 classifier: use the smallest text model you have pulled.
# Good options (fast on CPU): qwen2.5:1.5b, llama3.2:1b, phi3:mini
# Falls back to OLLAMA_MODEL if this model is not found.
LLM_ROUTER_MODEL = "qwen2.5:1.5b"

# ── Router layers ────────────────────────────────────────────────────────────
FUZZY_ENABLED    = True   # L2: requires `pip install rapidfuzz`
SEMANTIC_ENABLED = True   # L3: requires `pip install sentence-transformers`

# Sentence-transformer model for L3 — downloaded once (~80 MB), then cached.
# all-MiniLM-L6-v2 is fast on CPU and accurate enough for command routing.
SEMANTIC_MODEL = "all-MiniLM-L6-v2"

# Minimum cosine-similarity margin between top-1 and top-2 before L3 abstains.
# Too small = wrong intent wins by a hair. 0.05 is a safe conservative default.
SEMANTIC_MARGIN = 0.05

# ── Agent loop (Planner / Tier 2) ────────────────────────────────────────────
MAX_STEPS              = 15
STEP_PAUSE_SECS        = 0.3
SCREENSHOT_MAX_WIDTH   = 768
MAX_CONSECUTIVE_ERRORS = 3

# ── Terminal safety ───────────────────────────────────────────────────────────
SAFE_COMMAND_PREFIXES = {
    "python", "python3", "pip", "git",
    "dir", "ls", "echo", "type", "cat",
    "cd", "pwd", "where", "which",
    "node", "npm", "code",
}
TERMINAL_TIMEOUT = 30

# ── File operations ───────────────────────────────────────────────────────────
MAX_FILE_READ_LINES  = 200
FILE_SEARCH_SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv",
    "$Recycle.Bin", "AppData", "Windows",
    "Program Files", "Program Files (x86)",
}
FILE_SEARCH_MAX_DEPTH = 5
FILE_SEARCH_MAX_FILES = 200

# ── Location aliases (user-defined, voice-friendly names → real paths) ────────
# Dynamic aliases (desktop, my project, etc.) are resolved at runtime.
# Add your own here:
LOCATION_ALIASES: dict[str, str] = {
    # "college project": r"D:\Documents\College_DTU\Smart_Eren",
}

# ── Browser automation (Playwright) ──────────────────────────────────────────
# Persistent profile so logged-in state survives across runs.
# To install: pip install playwright && playwright install chromium
import os as _os
PLAYWRIGHT_USER_DATA_DIR = _os.path.join(
    _os.path.expanduser("~"), ".smart_eren", "browser_profile"
)
PLAYWRIGHT_HEADLESS = False   # show the browser window by default

# Prevent LangChain/LangGraph from phoning home to LangSmith.
# Set this before any langchain import.
_os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")
_os.environ.setdefault("LANGCHAIN_ENDPOINT", "")

# ── Voice ─────────────────────────────────────────────────────────────────────
VOICE_ENABLED      = True
WHISPER_MODEL_SIZE = "base.en"
VOICE_DEVICE: int | None = None
