"""Unicode keyboard input through Win32 SendInput.

Persian characters are sent as KEYEVENTF_UNICODE events, so the active keyboard
layout does not matter and no clipboard paste is required for normal typing.
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

logger = logging.getLogger("aava.sendinput")

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008
VK_RETURN = 0x0D
VK_TAB = 0x09
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


@dataclass(frozen=True)
class SendResult:
    ok: bool
    sent: int
    expected: int
    error_code: int = 0


_user32 = None


def _load():
    global _user32
    if _user32 is not None:
        return True
    if os.name != "nt":
        return False
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    u32.SendInput.restype = wintypes.UINT
    _user32 = u32
    return True


def _key_event(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0))


def unicode_to_inputs(text: str) -> list[INPUT]:
    """Translate text into SendInput Unicode events (one pair per UTF-16 unit)."""
    events: list[INPUT] = []
    for char in text:
        if char == "\r":
            continue
        if char == "\n":
            events.append(_key_event(vk=VK_RETURN))
            events.append(_key_event(vk=VK_RETURN, flags=KEYEVENTF_KEYUP))
            continue
        if char == "\t":
            char = " "
        encoded = char.encode("utf-16-le")
        for i in range(0, len(encoded), 2):
            unit = int.from_bytes(encoded[i:i + 2], "little")
            events.append(_key_event(scan=unit, flags=KEYEVENTF_UNICODE))
            events.append(_key_event(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    return events


def send_events(events: list[INPUT]) -> SendResult:
    if not events:
        return SendResult(True, 0, 0)
    if not _load():
        return SendResult(False, 0, len(events), error_code=0)
    array_type = INPUT * len(events)
    array = array_type(*events)
    sent = int(_user32.SendInput(len(events), array, ctypes.sizeof(INPUT)))
    err = ctypes.get_last_error() if sent != len(events) else 0
    if sent != len(events):
        logger.warning("send_input_incomplete", extra={"sent": sent, "expected": len(events), "winerror": err})
    return SendResult(sent == len(events), sent, len(events), err)


def send_unicode_text(text: str) -> SendResult:
    """Inject Unicode text at the current focus in one SendInput call."""
    return send_events(unicode_to_inputs(text))


def replay_trigger_combo(shortcut, replay_key) -> bool:
    """Restore AltGr/RightAlt + key after AAVA cancelled PTT for a key combo.

    Called from a short-lived worker thread, never inside the keyboard hook
    callback itself. The physical key-up events then arrive normally.
    """
    if not _load():
        return False
    # 1. Re-press the trigger key (Right Alt) as a scan-code key-down.
    trigger_scan = int(getattr(shortcut, "trigger_scan", 0) or 0)
    if trigger_scan:
        trigger_event = _key_event(
            scan=trigger_scan, flags=KEYEVENTF_SCANCODE | KEYEVENTF_EXTENDEDKEY
        )
        send_events([trigger_event])
        time.sleep(0.004)
    # 2. Press the other key; its physical key-up will arrive via the hook.
    if replay_key.scan:
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if replay_key.extended else 0)
        key_event = _key_event(scan=replay_key.scan, flags=flags)
    else:
        key_event = _key_event(vk=replay_key.vk)
    return send_events([key_event]).ok


def replay_in_thread(shortcut, replay_key) -> threading.Thread:
    thread = threading.Thread(
        target=lambda: _safe_replay(shortcut, replay_key),
        name="aava-altgr-replay",
        daemon=True,
    )
    thread.start()
    return thread


def _safe_replay(shortcut, replay_key) -> None:
    try:
        replay_trigger_combo(shortcut, replay_key)
    except Exception as exc:  # pragma: no cover
        logger.warning("altgr_replay_failed", extra={"error": str(exc)})
