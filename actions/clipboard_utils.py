"""Thin wrapper around pyperclip so callers don't import it directly."""

import pyperclip


def copy_to_clipboard(text: str) -> None:
    pyperclip.copy(text)


def read_clipboard() -> str:
    return pyperclip.paste()