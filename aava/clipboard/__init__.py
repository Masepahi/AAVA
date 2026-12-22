"""Windows clipboard integration (local only, no history or cloud sync)."""
from .winclip import get_clipboard_text, set_clipboard_text

__all__ = ["get_clipboard_text", "set_clipboard_text"]
