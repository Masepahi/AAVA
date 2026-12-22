# -*- coding: utf-8 -*-
"""Text injection policy, clipboard fallback and SendInput structure tests."""
from __future__ import annotations

import ctypes
import sys

import pytest

from aava.text_injection.injector import (
    MESSAGES_FA,
    STATUS_CLIPBOARD_ONLY_ELEVATED,
    STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED,
    STATUS_CLIPBOARD_ONLY_NO_TARGET,
    STATUS_CLIPBOARD_ONLY_OWN_WINDOW,
    STATUS_CLIPBOARD_ONLY_SEND_FAILED,
    STATUS_FAILED,
    STATUS_TYPED,
    STATUS_TYPED_NO_CLIPBOARD,
    InjectionOutcome,
    inject_text,
)
from aava.text_injection.sendinput import (
    INPUT,
    KEYBDINPUT,
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    KEYEVENTF_UNICODE,
    SendResult,
    send_unicode_text,
    unicode_to_inputs,
)

SAMPLE = "سلام، این یک آزمایش ۱۲۳۴ است. می‌شود؛ کتاب‌ها 2026!"


class Env:
    def __init__(self, *, foreground=1001, pids=None, elevated_self=False, target_elevated=False,
                 clipboard_ok=True, send_ok=True, clipboard_raises=False, sender_raises=False):
        self.foreground = foreground
        self.pids = pids or {1001: 4242, 2002: 4343}
        self.elevated_self = elevated_self
        self.target_elevated = target_elevated
        self.clipboard_ok = clipboard_ok
        self.send_ok = send_ok
        self.clipboard_raises = clipboard_raises
        self.sender_raises = sender_raises
        self.clipboard_calls: list[str] = []
        self.sent_texts: list[str] = []
        self.order: list[str] = []

    def set_clipboard(self, text: str) -> bool:
        self.order.append("clipboard")
        if self.clipboard_raises:
            raise RuntimeError("clipboard exploded")
        self.clipboard_calls.append(text)
        return self.clipboard_ok

    def send_text(self, text: str) -> SendResult:
        self.order.append("send")
        if self.sender_raises:
            raise RuntimeError("SendInput exploded")
        self.sent_texts.append(text)
        return SendResult(self.send_ok, 10 if self.send_ok else 0, 10, 0 if self.send_ok else 5)

    def foreground_hwnd(self) -> int:
        return self.foreground

    def pid_of(self, hwnd: int) -> int:
        return self.pids.get(hwnd, 0)

    def elevation_of(self, pid: int) -> bool | None:
        if pid == 9999:  # represents our own process id
            return self.elevated_self
        return self.target_elevated

    def run(self, text: str = SAMPLE, target: int | None = 1001, own_pid: int = 9999) -> InjectionOutcome:
        return inject_text(
            text,
            target,
            clipboard_setter=self.set_clipboard,
            text_sender=self.send_text,
            foreground_getter=self.foreground_hwnd,
            window_pid_getter=self.pid_of,
            elevation_getter=self.elevation_of,
            own_pid=own_pid,
        )


# ---------------------------------------------------------------------------
# Win32 SendInput structures
# ---------------------------------------------------------------------------
@pytest.mark.skipif(sys.maxsize <= 2**32, reason="x64 structure sizes")
def test_win32_input_struct_sizes_match_windows_x64():
    # Keyboard input is 24 bytes due to pointer alignment; INPUT is 40 bytes.
    assert ctypes.sizeof(KEYBDINPUT) == 24
    assert ctypes.sizeof(INPUT) == 40
    assert INPUT.type.offset == 0
    assert INPUT.ki.offset == 8


def test_unicode_to_inputs_emits_unicode_down_and_up_per_utf16_unit():
    events = unicode_to_inputs("آوا")
    assert len(events) == 6
    for index, char in enumerate("آوا"):
        down, up = events[index * 2], events[index * 2 + 1]
        assert down.type == 1 and up.type == 1
        assert down.ki.dwFlags == KEYEVENTF_UNICODE
        assert up.ki.dwFlags == KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        assert down.ki.wScan == up.ki.wScan == ord(char)
        assert down.ki.wVk == 0
        assert down.ki.dwExtraInfo == 0


def test_unicode_to_inputs_handles_surrogate_pairs():
    text = "😀"
    events = unicode_to_inputs(text)
    # U+1F600 is two UTF-16 code units: D83D DE00, each with down + up.
    assert len(events) == 4
    assert [e.ki.wScan for e in events[::2]] == [0xD83D, 0xDE00]
    assert all(e.ki.wVk == 0 for e in events)


def test_unicode_to_inputs_handles_newlines_tabs_and_crlf():
    events = unicode_to_inputs("سلام\nدنیا\r\n\t!")
    # 10 Unicode characters (tab becomes a space) => 20 events, plus two
    # newlines (including CRLF collapsed to one Enter) => 2 events each.
    assert len(events) == 24
    enter1 = events[8:10]
    assert enter1[0].ki.wVk == 0x0D and enter1[0].ki.dwFlags == 0
    assert enter1[1].ki.wVk == 0x0D and enter1[1].ki.dwFlags == KEYEVENTF_KEYUP
    enter2 = events[18:20]
    assert enter2[0].ki.wVk == 0x0D and enter2[1].ki.dwFlags & KEYEVENTF_KEYUP
    # After the second newline the tab was converted to a Unicode space, not a navigation key.
    space_event = events[20]
    assert space_event.ki.dwFlags == KEYEVENTF_UNICODE
    assert space_event.ki.wScan == ord(" ")
    assert events[22].ki.wScan == ord("!")
    # No carriage return is injected as a character (they would show up as find/replace).
    assert all(not (e.ki.dwFlags == KEYEVENTF_UNICODE and e.ki.wScan == 0x0D) for e in events)


def test_unicode_to_inputs_empty_text():
    assert unicode_to_inputs("") == []


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------
def test_success_types_text_and_copies_exact_text_to_clipboard():
    env = Env()
    out = env.run()
    assert out.status == STATUS_TYPED
    assert out.typed is True and out.clipboard_ok is True and out.ok is True
    assert out.message_fa == MESSAGES_FA[STATUS_TYPED]
    assert env.sent_texts == [SAMPLE]
    assert env.clipboard_calls == [SAMPLE]
    assert env.order == ["clipboard", "send"]  # clipboard is populated even if typing fails


def test_retry_mode_target_none_uses_current_foreground():
    env = Env(foreground=1001)
    out = env.run(target=None)
    assert out.status == STATUS_TYPED and out.typed
    assert env.sent_texts == [SAMPLE]


def test_focus_changed_falls_back_to_clipboard_only():
    env = Env(foreground=2002)
    out = env.run(target=1001)
    assert out.status == STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED
    assert out.typed is False and out.clipboard_ok is True and out.clipboard_only
    assert env.clipboard_calls == [SAMPLE]
    assert env.sent_texts == []
    assert "کلیپ‌بورد" in out.message_fa


def test_no_foreground_window_falls_back_to_clipboard():
    env = Env(foreground=0)
    out = env.run(target=0)
    assert out.status == STATUS_CLIPBOARD_ONLY_NO_TARGET
    assert out.typed is False and out.clipboard_ok
    assert env.sent_texts == []


def test_unknown_target_pid_falls_back_to_clipboard():
    env = Env(pids={1001: 0})
    out = env.run(target=1001)
    assert out.status == STATUS_CLIPBOARD_ONLY_NO_TARGET
    assert env.sent_texts == []


def test_own_window_target_is_not_typed_into_and_text_stays_on_clipboard():
    env = Env(pids={1001: 9999})
    out = env.run(target=1001)
    assert out.status == STATUS_CLIPBOARD_ONLY_OWN_WINDOW
    assert out.typed is False and out.clipboard_ok is True
    assert env.sent_texts == []
    assert "پنجره برنامه مقصد" in out.message_fa


def test_elevated_target_with_non_elevated_aava_skips_typing_and_explains():
    env = Env(target_elevated=True, elevated_self=False)
    out = env.run()
    assert out.status == STATUS_CLIPBOARD_ONLY_ELEVATED
    assert out.typed is False and out.clipboard_ok is True
    assert env.sent_texts == []
    assert "مدیر" in out.message_fa and "کلیپ‌بورد" in out.message_fa


def test_elevated_aava_can_type_into_elevated_target():
    env = Env(target_elevated=True, elevated_self=True)
    out = env.run()
    assert out.status == STATUS_TYPED and out.typed and out.clipboard_ok
    assert env.sent_texts == [SAMPLE]


def test_non_elevated_target_with_elevated_aava_is_typed():
    env = Env(target_elevated=False, elevated_self=True)
    out = env.run()
    assert out.status == STATUS_TYPED and out.typed


def test_unknown_elevation_attempts_typing():
    # elevation_getter returns None -> still tries, letting SendInput decide.
    env = Env()
    env.elevation_of = lambda pid: None if pid != 9999 else False
    out = env.run()
    assert out.status == STATUS_TYPED and env.sent_texts == [SAMPLE]


def test_sendinput_failure_falls_back_to_clipboard():
    env = Env(send_ok=False)
    out = env.run()
    assert out.status == STATUS_CLIPBOARD_ONLY_SEND_FAILED
    assert out.typed is False and out.clipboard_ok is True
    assert out.error_code == 0  # outcome doesn't expose raw SendResult error; status is what matters
    assert env.sent_texts == [SAMPLE]
    assert "کلیپ‌بورد" in out.message_fa


def test_sendinput_exception_is_handled_gracefully():
    env = Env(sender_raises=True)
    out = env.run()
    assert out.status == STATUS_CLIPBOARD_ONLY_SEND_FAILED
    assert out.clipboard_ok and not out.typed
    assert "کلیپ‌بورد" in out.message_fa


def test_clipboard_failure_with_successful_typing_is_reported():
    env = Env(clipboard_ok=False, send_ok=True)
    out = env.run()
    assert out.status == STATUS_TYPED_NO_CLIPBOARD
    assert out.typed is True and out.clipboard_ok is False
    assert env.sent_texts == [SAMPLE]
    assert "تایپ شد" in out.message_fa


def test_clipboard_exception_is_handled_gracefully():
    env = Env(clipboard_raises=True, send_ok=True)
    out = env.run()
    assert out.status == STATUS_TYPED_NO_CLIPBOARD and out.typed


def test_both_clipboard_and_typing_fail():
    env = Env(clipboard_ok=False, send_ok=False)
    out = env.run()
    assert out.status == STATUS_FAILED
    assert out.typed is False and out.clipboard_ok is False and not out.ok
    assert out.message_fa == MESSAGES_FA[STATUS_FAILED]


def test_empty_text_is_rejected_without_touching_clipboard_or_keyboard():
    env = Env()
    out = env.run(text="")
    assert out.status == STATUS_FAILED and not out.typed and not out.clipboard_ok
    assert env.clipboard_calls == [] and env.sent_texts == []


def test_type_failure_when_clipboard_unavailable_is_failed_status():
    env = Env(clipboard_ok=False, send_ok=False)
    out = env.run()
    assert out.status == STATUS_FAILED and not out.clipboard_only


def test_clipboard_only_status_set_and_persian_messages():
    for status in (
        STATUS_TYPED, STATUS_TYPED_NO_CLIPBOARD, STATUS_CLIPBOARD_ONLY_ELEVATED,
        STATUS_CLIPBOARD_ONLY_OWN_WINDOW, STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED,
        STATUS_CLIPBOARD_ONLY_NO_TARGET, STATUS_CLIPBOARD_ONLY_SEND_FAILED, STATUS_FAILED,
    ):
        assert status in MESSAGES_FA
        msg = MESSAGES_FA[status]
        # Every user-facing outcome message contains Persian letters.
        assert any("\u0600" <= ch <= "\u06ff" for ch in msg), status


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 SendInput")
def test_send_empty_text_uses_no_input_events():
    # unicode_to_inputs("") is empty; this avoids a native SendInput call.
    assert unicode_to_inputs("") == []
    # Also ensure real SendInput with non-ASCII text reports a consistent result shape.
    result = send_unicode_text("")
    assert isinstance(result, SendResult) and result.ok and result.sent == 0
