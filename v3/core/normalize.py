import re

# Alias map: expands common synonyms so L1-L3 see a consistent vocabulary.
# Keep this conservative — only unambiguous synonyms.
_ALIASES: list[tuple[str, str]] = [
    ("vs code", "vscode"),
    ("visual studio code", "vscode"),
    ("visual studio", "vscode"),
    ("microsoft edge", "edge"),
    ("google chrome", "chrome"),
    ("mozilla firefox", "firefox"),
    ("internet explorer", "ie"),
    ("file explorer", "explorer"),
    ("command prompt", "cmd"),
    ("task manager", "taskmgr"),
    ("my folder", "my directory"),
    ("this folder", "this directory"),
    ("the folder", "the directory"),
    ("in folder", "in directory"),
]


def normalize(text: str) -> str:
    """Lowercase, collapse whitespace, expand common synonyms."""
    t = text.lower().strip()
    t = re.sub(r"\s+", " ", t)
    for alias, replacement in _ALIASES:
        t = t.replace(alias, replacement)
    return t
