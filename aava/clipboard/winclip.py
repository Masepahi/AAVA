"""Windows clipboard (CF_UNICODETEXT) accessed directly through Win32.

Direct Win32 access avoids Qt's event-loop requirement, so the same code works
from the transcription worker thread. Operations retry briefly because another
application may hold the clipboard open for a few milliseconds.
"""
from __future__ import annotations

import ctypes
import logging
import os
import time
from ctypes import wintypes

logger = logging.getLogger("aava.clipboard")

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
DEFAULT_RETRIES = 12
RETRY_DELAY = 0.02

_kernel32 = None
_user32 = None


def _load():
    global _kernel32, _user32
    if _kernel32 is not None:
        return True
    if os.name != "nt":
        return False
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.restype = wintypes.BOOL
    k32.GlobalFree.argtypes = [ctypes.c_void_p]
    k32.GlobalFree.restype = ctypes.c_void_p
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.OpenClipboard.restype = wintypes.BOOL
    u32.CloseClipboard.argtypes = []
    u32.CloseClipboard.restype = wintypes.BOOL
    u32.EmptyClipboard.argtypes = []
    u32.EmptyClipboard.restype = wintypes.BOOL
    u32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    u32.SetClipboardData.restype = ctypes.c_void_p
    u32.GetClipboardData.argtypes = [wintypes.UINT]
    u32.GetClipboardData.restype = ctypes.c_void_p
    u32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    u32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    _kernel32, _user32 = k32, u32
    return True


def set_clipboard_text(text: str, retries: int = DEFAULT_RETRIES) -> bool:
    """Replace clipboard contents with ``text`` as UTF-16. Returns success."""
    if not isinstance(text, str):
        raise TypeError("clipboard text must be str")
    if not _load():
        return False
    payload = (text + "\0").encode("utf-16-le")
    size = len(payload)
    for attempt in range(max(1, retries)):
        if not _user32.OpenClipboard(None):
            time.sleep(RETRY_DELAY)
            continue
        handle = None
        success = False
        try:
            if not _user32.EmptyClipboard():
                continue
            handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            if not handle:
                continue
            ptr = _kernel32.GlobalLock(handle)
            if not ptr:
                _kernel32.GlobalFree(handle)
                handle = None
                continue
            try:
                ctypes.memmove(ptr, payload, size)
            finally:
                _kernel32.GlobalUnlock(handle)
            if _user32.SetClipboardData(CF_UNICODETEXT, handle):
                # Ownership passed to Windows on success.
                handle = None
                success = True
            else:
                err = ctypes.get_last_error()
                logger.warning("clipboard_set_failed", extra={"attempt": attempt + 1, "winerror": err})
        finally:
            if handle:
                _kernel32.GlobalFree(handle)
            _user32.CloseClipboard()
        if success:
            return True
        time.sleep(RETRY_DELAY)
    logger.error("clipboard_set_exhausted_retries")
    return False


def get_clipboard_text(retries: int = 6) -> str:
    """Read clipboard Unicode text. Returns '' when empty/unavailable."""
    if not _load():
        return ""
    for _ in range(max(1, retries)):
        if not _user32.OpenClipboard(None):
            time.sleep(RETRY_DELAY)
            continue
        try:
            if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return ""
            handle = _user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = _kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                _kernel32.GlobalUnlock(handle)
        finally:
            _user32.CloseClipboard()
    return ""
