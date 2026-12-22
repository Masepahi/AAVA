"""Automatic Unicode text injection with clipboard fallback."""
from .injector import (
    CLIPBOARD_ONLY_STATUSES,
    InjectionOutcome,
    MESSAGES_FA,
    inject_text,
)
from .win32 import get_foreground_window, get_window_pid, is_process_elevated

__all__ = [
    "CLIPBOARD_ONLY_STATUSES", "InjectionOutcome", "MESSAGES_FA", "inject_text",
    "get_foreground_window", "get_window_pid", "is_process_elevated",
]
