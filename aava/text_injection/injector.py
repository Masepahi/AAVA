"""Text injection policy: clipboard copy + Unicode typing with safe fallbacks."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Callable

from ..clipboard.winclip import set_clipboard_text
from .sendinput import SendResult, send_unicode_text
from .win32 import get_foreground_window, get_window_pid, is_process_elevated

logger = logging.getLogger("aava.text_injection")

STATUS_TYPED = "typed"
STATUS_TYPED_NO_CLIPBOARD = "typed_no_clipboard"
STATUS_CLIPBOARD_ONLY_ELEVATED = "clipboard_only_elevated"
STATUS_CLIPBOARD_ONLY_OWN_WINDOW = "clipboard_only_own_window"
STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED = "clipboard_only_focus_changed"
STATUS_CLIPBOARD_ONLY_NO_TARGET = "clipboard_only_no_target"
STATUS_CLIPBOARD_ONLY_SEND_FAILED = "clipboard_only_send_failed"
STATUS_FAILED = "failed"

CLIPBOARD_ONLY_STATUSES = {
    STATUS_CLIPBOARD_ONLY_ELEVATED,
    STATUS_CLIPBOARD_ONLY_OWN_WINDOW,
    STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED,
    STATUS_CLIPBOARD_ONLY_NO_TARGET,
    STATUS_CLIPBOARD_ONLY_SEND_FAILED,
}

MESSAGES_FA = {
    STATUS_TYPED: "متن در برنامه مقصد تایپ و در کلیپ‌بورد کپی شد.",
    STATUS_TYPED_NO_CLIPBOARD: "متن تایپ شد، اما کپی آن به کلیپ‌بورد ممکن نشد.",
    STATUS_CLIPBOARD_ONLY_ELEVATED: (
        "این پنجره با دسترسی مدیر اجرا شده است؛ متن در کلیپ‌بورد کپی شد. "
        "برای تایپ مستقیم، آوا را با دسترسی مدیر اجرا کنید."
    ),
    STATUS_CLIPBOARD_ONLY_OWN_WINDOW: (
        "متن در کلیپ‌بورد کپی شد. برای درج خودکار، پنجره برنامه مقصد باید فعال باشد."
    ),
    STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED: (
        "پنجره مقصد تغییر کرده بود؛ متن در کلیپ‌بورد کپی شد و برای درج خودکار در پنجره جدید استفاده کنید."
    ),
    STATUS_CLIPBOARD_ONLY_NO_TARGET: (
        "پنجره مقصد شناسایی نشد؛ متن در کلیپ‌بورد کپی شد."
    ),
    STATUS_CLIPBOARD_ONLY_SEND_FAILED: (
        "درج خودکار در این برنامه ممکن نشد؛ متن در کلیپ‌بورد کپی شد."
    ),
    STATUS_FAILED: "تایپ متن و کپی به کلیپ‌بورد ناموفق بود.",
}


@dataclass(frozen=True)
class InjectionOutcome:
    typed: bool
    clipboard_ok: bool
    status: str
    message_fa: str
    sent_events: int = 0
    error_code: int = 0

    @property
    def ok(self) -> bool:
        return self.status == STATUS_TYPED

    @property
    def clipboard_only(self) -> bool:
        return self.status in CLIPBOARD_ONLY_STATUSES


def inject_text(
    text: str,
    target_hwnd: int | None = None,
    *,
    clipboard_setter: Callable[[str], bool] = set_clipboard_text,
    text_sender: Callable[[str], SendResult] = send_unicode_text,
    foreground_getter: Callable[[], int] = get_foreground_window,
    window_pid_getter: Callable[[int], int] = get_window_pid,
    elevation_getter: Callable[[int], bool | None] = is_process_elevated,
    own_pid: int | None = None,
) -> InjectionOutcome:
    """Copy ``text`` to clipboard and type it into the intended focused window.

    ``target_hwnd`` is the foreground window captured when the PTT key was
    released. For retries pass ``None`` to use whichever window is focused at
    injection time. If typing is unsafe or impossible the text stays on the
    clipboard and a clear Persian explanation is returned.
    """
    if not isinstance(text, str) or not text:
        return InjectionOutcome(False, False, STATUS_FAILED, "متنی برای درج وجود ندارد.")

    own_pid = os.getpid() if own_pid is None else own_pid
    clipboard_ok = False
    try:
        clipboard_ok = bool(clipboard_setter(text))
    except Exception:
        logger.exception("clipboard_setter_raised")
        clipboard_ok = False

    def fallback(status: str) -> InjectionOutcome:
        if clipboard_ok:
            return InjectionOutcome(False, True, status, MESSAGES_FA[status])
        return InjectionOutcome(False, False, STATUS_FAILED, MESSAGES_FA[STATUS_FAILED])

    try:
        current_hwnd = int(foreground_getter() or 0)
    except Exception:
        current_hwnd = 0
    target = int(target_hwnd) if target_hwnd else current_hwnd
    if not target:
        return fallback(STATUS_CLIPBOARD_ONLY_NO_TARGET)
    if target_hwnd and current_hwnd and current_hwnd != target:
        return fallback(STATUS_CLIPBOARD_ONLY_FOCUS_CHANGED)

    try:
        target_pid = int(window_pid_getter(target) or 0)
    except Exception:
        target_pid = 0
    if not target_pid:
        return fallback(STATUS_CLIPBOARD_ONLY_NO_TARGET)
    if target_pid == own_pid:
        return fallback(STATUS_CLIPBOARD_ONLY_OWN_WINDOW)

    try:
        self_elevated = bool(elevation_getter(own_pid))
        target_elevated = elevation_getter(target_pid)
    except Exception:
        self_elevated, target_elevated = False, None
    if target_elevated is True and not self_elevated:
        logger.info("injection_skipped_elevated_target")
        return fallback(STATUS_CLIPBOARD_ONLY_ELEVATED)

    try:
        result = text_sender(text)
    except Exception:
        logger.exception("text_sender_raised")
        result = SendResult(False, 0, 0, error_code=0)

    if result.ok:
        if clipboard_ok:
            return InjectionOutcome(True, True, STATUS_TYPED, MESSAGES_FA[STATUS_TYPED], result.sent)
        return InjectionOutcome(True, False, STATUS_TYPED_NO_CLIPBOARD,
                                MESSAGES_FA[STATUS_TYPED_NO_CLIPBOARD], result.sent)
    return fallback(STATUS_CLIPBOARD_ONLY_SEND_FAILED)
