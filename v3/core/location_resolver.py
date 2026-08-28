"""
Centralized location resolution — no downstream code (especially the LLM) ever
invents a filesystem path. Resolution priority:

  1. Explicit absolute path in text  (e.g. D:\\..., /home/...)
  2. Context.last_directory          (pronoun-style follow-ups: "same folder")
  3. Config + dynamic aliases        (voice-friendly: "my project", "desktop")
  4. ask_user                        (disambiguation prompt)
"""

import os
import re
import json
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
import v3.config as config


class LocationResolver:

    # ── Dynamic alias building ────────────────────────────────────────────────

    def _dynamic_aliases(self) -> dict[str, str]:
        home = Path.home()
        aliases: dict[str, str] = {
            "desktop":   str(home / "Desktop"),
            "documents": str(home / "Documents"),
            "downloads": str(home / "Downloads"),
            "pictures":  str(home / "Pictures"),
            "music":     str(home / "Music"),
            "videos":    str(home / "Videos"),
            "current":   str(Path.cwd()),
            "here":      str(Path.cwd()),
        }
        for alias, path in config.LOCATION_ALIASES.items():
            aliases[alias.lower()] = os.path.expandvars(os.path.expanduser(path))

        git_root = self._find_git_root(Path.cwd())
        if git_root:
            aliases["my project"]   = str(git_root)
            aliases["this project"] = str(git_root)
            aliases["project"]      = str(git_root)

        vscode_recent = self._vscode_recent_folder()
        if vscode_recent:
            aliases["my vs code project"] = str(vscode_recent)
            aliases["vscode project"]     = str(vscode_recent)
            aliases.setdefault("my project", str(vscode_recent))

        return aliases

    @staticmethod
    def _find_git_root(start: Path) -> Path | None:
        for parent in [start, *start.parents]:
            if (parent / ".git").exists():
                return parent
        return None

    @staticmethod
    def _vscode_recent_folder() -> Path | None:
        storage = Path(os.environ.get("APPDATA", "")) / "Code" / "User" / "globalStorage" / "storage.json"
        if not storage.exists():
            return None
        try:
            data = json.loads(storage.read_text(encoding="utf-8", errors="ignore"))
            entries = data.get("openedPathsList", {}).get("workspaces3", [])
            for entry in entries:
                uri = entry if isinstance(entry, str) else entry.get("folderUri", "")
                if uri.startswith("file:///"):
                    p = Path(uri[8:].replace("/", "\\") if "\\" not in uri else uri[8:])
                    if p.exists():
                        return p
        except Exception:
            pass
        return None

    # ── Public API ────────────────────────────────────────────────────────────

    def resolve(self, raw: str, ask_fn=None, ctx=None) -> str | None:
        """
        Resolve `raw` (a fragment of the user's command, or an empty string)
        to an absolute path.  Returns None if the user cancelled.
        """
        # 1. Explicit absolute Windows or Unix path — always wins
        m = re.search(r"([A-Za-z]:[/\\][^\s,]*|/[^\s,]+)", raw)
        if m:
            p = os.path.expandvars(os.path.expanduser(m.group(1)))
            if Path(p).exists():
                return p

        # 2. Context carry-over ("same place", "there", "it")
        if ctx and ctx.last_directory and any(
            kw in raw for kw in ("same", "there", "it", "that", "previous")
        ):
            return ctx.last_directory

        # 3. Config + dynamic aliases
        aliases = self._dynamic_aliases()
        for alias in sorted(aliases, key=len, reverse=True):
            if alias in raw:
                return aliases[alias]

        # 4. Ask user
        if ask_fn:
            hint = "Where should I search?\n\nYou can say:\n"
            hint += "\n".join(f"  • {a}" for a in sorted(aliases)[:8])
            answer = ask_fn(hint)
            if answer:
                return os.path.expandvars(os.path.expanduser(answer.strip()))
            return None

        return str(Path.cwd())

    def find_files_fast(self, root: str, extension: str = ".py") -> list[Path]:
        """Depth-limited, skip-dir-aware file search."""
        results: list[Path] = []
        skip = config.FILE_SEARCH_SKIP_DIRS
        root_path = Path(root)

        for dirpath, dirnames, filenames in os.walk(root):
            depth = len(Path(dirpath).relative_to(root_path).parts)
            if depth >= config.FILE_SEARCH_MAX_DEPTH:
                dirnames.clear()
                continue
            dirnames[:] = [d for d in dirnames if d not in skip]
            for f in filenames:
                if f.endswith(extension):
                    results.append(Path(dirpath) / f)
                    if len(results) >= config.FILE_SEARCH_MAX_FILES:
                        return results
        return results
