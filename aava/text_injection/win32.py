"""Foreground window inspection (focus, owning process, elevation)."""
from __future__ import annotations

import ctypes
import logging
import os
from ctypes import wintypes

logger = logging.getLogger("aava.text_injection.win32")

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TokenElevation = 20


def _load():
    if os.name != "nt":
        return None, None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    a32 = ctypes.WinDLL("advapi32", use_last_error=True)
    u32.GetForegroundWindow.argtypes = []
    u32.GetForegroundWindow.restype = ctypes.c_void_p
    u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    a32.OpenProcessToken.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    a32.OpenProcessToken.restype = wintypes.BOOL
    a32.GetTokenInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    ]
    a32.GetTokenInformation.restype = wintypes.BOOL
    return k32, u32, a32


def get_foreground_window() -> int:
    if os.name != "nt":
        return 0
    try:
        _, u32, _ = _load()
        return int(u32.GetForegroundWindow() or 0)
    except Exception as exc:
        logger.warning("get_foreground_window_failed", extra={"error": str(exc)})
        return 0


def get_window_pid(hwnd: int) -> int:
    if os.name != "nt" or not hwnd:
        return 0
    try:
        _, u32, _ = _load()
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(ctypes.c_void_p(int(hwnd)), ctypes.byref(pid))
        return int(pid.value)
    except Exception as exc:
        logger.warning("get_window_pid_failed", extra={"error": str(exc)})
        return 0


def _token_elevation(process_handle) -> bool | None:
    k32, _, a32 = _load()
    token = ctypes.c_void_p()
    if not a32.OpenProcessToken(process_handle, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        elevation = wintypes.DWORD(0)
        returned = wintypes.DWORD(0)
        ok = a32.GetTokenInformation(
            token, TokenElevation, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(returned)
        )
        if not ok:
            return None
        return bool(elevation.value)
    finally:
        try:
            k32.CloseHandle(token)
        except Exception:
            pass


def is_process_elevated(pid: int | None = None) -> bool | None:
    """True if elevated, False if not, None if the process cannot be inspected."""
    if os.name != "nt":
        return False
    k32, _, _ = _load()
    handle = None
    try:
        if pid is None or pid == os.getpid():
            handle = k32.GetCurrentProcess()
            owned = False
        else:
            handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            owned = True
        if not handle:
            return None
        result = _token_elevation(handle)
        if owned:
            k32.CloseHandle(handle)
        return result
    except Exception as exc:
        logger.warning("elevation_check_failed", extra={"error": str(exc)})
        return None
