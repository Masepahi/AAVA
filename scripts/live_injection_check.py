"""Live windows-desktop check: real Unicode typing into a separate process.

Run explicitly (it briefly takes foreground focus):
    python scripts/live_injection_check.py
Exit code 0 only if the target process received exactly the Persian sample and
the clipboard contains exactly the same text.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aava.clipboard import get_clipboard_text, set_clipboard_text  # noqa: E402
from aava.text_injection import get_foreground_window, get_window_pid, inject_text  # noqa: E402

SAMPLE = "سلام، این یک آزمایش ۱۲۳۴ است. می‌شود و نمی‌شود؛ کتاب‌ها 2026!"

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
_user32.AttachThreadInput.restype = wintypes.BOOL
_user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
_user32.BringWindowToTop.restype = wintypes.BOOL
_user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
_user32.ShowWindow.restype = wintypes.BOOL
_user32.IsWindow.argtypes = [ctypes.c_void_p]
_user32.IsWindow.restype = wintypes.BOOL
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def force_foreground(hwnd: int) -> bool:
    fg = get_foreground_window()
    cur = int(_kernel32.GetCurrentThreadId())
    fg_tid = int(_user32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None)) if fg else 0
    tgt_tid = int(_user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), None))
    attached: list[int] = []
    for tid in {fg_tid, tgt_tid}:
        if tid and tid != cur and _user32.AttachThreadInput(cur, tid, True):
            attached.append(tid)
    try:
        _user32.ShowWindow(ctypes.c_void_p(hwnd), 9)
        _user32.BringWindowToTop(ctypes.c_void_p(hwnd))
        return bool(_user32.SetForegroundWindow(ctypes.c_void_p(hwnd)))
    finally:
        for tid in attached:
            _user32.AttachThreadInput(cur, tid, False)


def main() -> int:
    old_clipboard = get_clipboard_text()
    previous_foreground = get_foreground_window()
    status_path = Path(tempfile.gettempdir()) / f"aava_typing_target_{os.getpid()}.json"
    if status_path.exists():
        status_path.unlink()
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "tests" / "helpers" / "typing_target.py"), str(status_path)],
        cwd=str(ROOT),
    )
    try:
        status = None
        deadline = time.time() + 15
        while time.time() < deadline:
            if status_path.is_file():
                try:
                    status = json.loads(status_path.read_text(encoding="utf-8"))
                    if status.get("hwnd"):
                        break
                except (ValueError, OSError):
                    pass
            if proc.poll() is not None:
                print("helper exited early", proc.returncode)
                return 2
            time.sleep(0.1)
        if not status:
            print("helper window did not appear")
            return 2
        hwnd = int(status["hwnd"])
        if not force_foreground(hwnd):
            print("could not bring helper window to foreground")
            return 2
        time.sleep(0.35)
        fg = get_foreground_window()
        print("foreground:", fg, "target:", hwnd, "target_pid:", status["pid"], "fg_pid:", get_window_pid(fg))
        if fg != hwnd:
            print("foreground did not switch to the test target; aborting without typing")
            return 2
        outcome = inject_text(SAMPLE, hwnd)
        print("outcome:", outcome.status, "typed:", outcome.typed, "clipboard:", outcome.clipboard_ok,
              "events:", outcome.sent_events)
        time.sleep(1.0)
        final = json.loads(status_path.read_text(encoding="utf-8"))
        received = final.get("text", "")
        clip = get_clipboard_text()
        print("received equals sample:", received == SAMPLE)
        print("clipboard equals sample:", clip == SAMPLE)
        if received != SAMPLE:
            print("received repr:", repr(received))
        return 0 if (outcome.typed and received == SAMPLE and clip == SAMPLE) else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
        try:
            status_path.unlink()
        except OSError:
            pass
        if old_clipboard is not None:
            set_clipboard_text(old_clipboard)
        if previous_foreground and _user32.IsWindow(ctypes.c_void_p(previous_foreground)):
            force_foreground(previous_foreground)


if __name__ == "__main__":
    raise SystemExit(main())
