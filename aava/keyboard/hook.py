"""Windows low-level keyboard hook for Push-to-Talk.

A dedicated daemon thread owns the WH_KEYBOARD_LL hook and a Win32 message
loop. The hook callback does almost no work: it asks the pure :class:`HookState`
for a decision and forwards press/release/cancel callbacks. Qt slots connected
to those callbacks are therefore executed asynchronously on the GUI thread.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable

from .shortcuts import (
    Action,
    DEFAULT_ACTIVATION_MODE,
    HookDecision,
    KeyModifiers,
    LLKHF_EXTENDED,
    ACTIVATION_HOLD,
    VK_CONTROL,
    VK_ESCAPE,
    VK_LWIN,
    VK_MENU,
    VK_RCONTROL,
    VK_RMENU,
    VK_RWIN,
    VK_SHIFT,
    VK_SPACE,
    create_hook_state,
    get_shortcut,
    normalize_activation_mode,
)

logger = logging.getLogger("aava.keyboard.hook")

WH_KEYBOARD_LL = 13
HC_ACTION = 0
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED_FLAG = 0x10
LLKHF_LOWER_IL_INJECTED_FLAG = 0x02


class KeyboardHookError(RuntimeError):
    pass


if hasattr(ctypes, "WINFUNCTYPE"):
    HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
else:  # pragma: no cover - non-Windows import for docs/tests
    HOOKPROC = ctypes.CFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KeyboardHook:
    def __init__(
        self,
        shortcut_id: str = "right_alt",
        on_press: Callable[[], None] | None = None,
        on_release: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        replay_func: Callable[[object, object], None] | None = None,
        activation_mode: str = DEFAULT_ACTIVATION_MODE,
        clock: Callable[[], float] | None = None,
    ):
        self._clock = clock
        self._activation_mode = normalize_activation_mode(activation_mode)
        self.state = create_hook_state(shortcut_id, self._activation_mode, clock=clock)
        self.on_press = on_press
        self.on_release = on_release
        self.on_cancel = on_cancel
        self._replay_func = replay_func
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._hook_handle = None
        self._proc = None
        self._ready = threading.Event()
        self._error: str | None = None
        self._user32 = None
        self._kernel32 = None

    # ---- lifecycle -----------------------------------------------------
    @property
    def running(self) -> bool:
        return bool(
            self._hook_handle
            and self._thread is not None
            and self._thread.is_alive()
        )

    def start(self) -> None:
        if self.running:
            return
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run, name="aava-keyboard-hook", daemon=True)
        self._thread.start()
        if not self._ready.wait(5.0):
            raise KeyboardHookError("keyboard hook thread did not start in time")
        if self._error:
            raise KeyboardHookError(self._error)
        logger.info("keyboard_hook_started", extra={
            "shortcut": self.state.shortcut.id, "activation_mode": self._activation_mode,
        })

    def stop(self) -> None:
        thread = self._thread
        if thread is None:
            return
        if self._thread_id and self._user32 is not None:
            try:
                self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            except Exception as exc:
                logger.warning("keyboard_hook_post_quit_failed", extra={"error": str(exc)})
        thread.join(timeout=2.0)
        if thread.is_alive():
            logger.warning("keyboard_hook_stop_timeout")
        self._thread = None
        self._thread_id = 0
        logger.info("keyboard_hook_stopped")

    def update_shortcut(self, shortcut_id: str, activation_mode: str | None = None) -> None:
        mode = self._activation_mode if activation_mode is None else normalize_activation_mode(activation_mode)
        with self._lock:
            self._activation_mode = mode
            self.state = create_hook_state(shortcut_id, mode, clock=self._clock)
        logger.info("keyboard_hook_shortcut_changed", extra={
            "shortcut": shortcut_id, "activation_mode": mode,
        })

    def interaction_finished(self) -> None:
        """Controller informs the state machine that recording ended or was refused."""
        with self._lock:
            finish = getattr(self.state, "finish_interaction", None)
            if callable(finish):
                finish()

    # ---- Win32 thread --------------------------------------------------
    def _run(self) -> None:
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            user32.CallNextHookEx.restype = ctypes.c_ssize_t
            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
            user32.SetWindowsHookExW.restype = ctypes.c_void_p
            user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL
            user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            user32.GetMessageW.restype = wintypes.BOOL
            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user32.GetAsyncKeyState.restype = ctypes.c_short
            user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.PostThreadMessageW.restype = wintypes.BOOL
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = ctypes.c_void_p
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
            self._user32 = user32
            self._kernel32 = kernel32

            proc = HOOKPROC(self._hook_proc)
            self._proc = proc  # keep alive for the lifetime of the hook
            hmod = kernel32.GetModuleHandleW(None)
            hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, proc, hmod, 0)
            self._thread_id = int(kernel32.GetCurrentThreadId())
            if not hook:
                self._error = f"SetWindowsHookExW failed (winerror {ctypes.get_last_error()})"
                self._ready.set()
                return
            self._hook_handle = hook
            self._ready.set()
            msg = wintypes.MSG()
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # pragma: no cover - requires Windows
            self._error = str(exc)
            logger.exception("keyboard_hook_thread_failed")
            self._ready.set()
        finally:
            hook = self._hook_handle
            self._hook_handle = None
            if hook and self._user32 is not None:
                try:
                    self._user32.UnhookWindowsHookEx(hook)
                except Exception:
                    pass
            self._ready.set()

    def _physical_down(self, vk: int) -> bool:
        user32 = self._user32
        if user32 is None:
            return False
        try:
            return bool(user32.GetAsyncKeyState(vk) & 0x8000)
        except Exception:
            return False

    def _modifiers(self) -> KeyModifiers:
        return KeyModifiers(
            ctrl=self._physical_down(VK_CONTROL),
            shift=self._physical_down(VK_SHIFT),
            alt=self._physical_down(VK_MENU),
            win=self._physical_down(VK_LWIN) or self._physical_down(VK_RWIN),
        )

    def _hook_proc(self, nCode, wParam, lParam):
        try:
            if nCode == HC_ACTION:
                wparam = int(wParam)
                is_down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_up = wparam in (WM_KEYUP, WM_SYSKEYUP)
                if is_down or is_up:
                    kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    with self._lock:
                        decision = self.state.process(
                            int(kb.vkCode),
                            int(kb.scanCode),
                            int(kb.flags),
                            is_down,
                            self._modifiers(),
                        )
                    if decision.action is not None or decision.replay is not None:
                        self._execute(decision)
                    if decision.suppress:
                        return 1
        except Exception:
            logger.exception("keyboard_hook_callback_error")
        return self._user32.CallNextHookEx(None, nCode, wParam, lParam)

    def _execute(self, decision: HookDecision) -> None:
        try:
            if decision.action == Action.PRESS and self.on_press:
                self.on_press()
            elif decision.action == Action.RELEASE and self.on_release:
                self.on_release()
            elif decision.action == Action.CANCEL and self.on_cancel:
                self.on_cancel()
        except Exception:
            logger.exception("keyboard_hook_action_handler_error", extra={"action": str(decision.action)})
        if decision.replay is not None:
            self._start_replay(decision.replay)

    def _start_replay(self, replay_key) -> None:
        shortcut = self.state.shortcut
        if self._replay_func is not None:
            threading.Thread(
                target=lambda: self._replay_func(shortcut, replay_key),
                name="aava-altgr-replay", daemon=True,
            ).start()
        else:
            from ..text_injection.sendinput import replay_in_thread

            replay_in_thread(shortcut, replay_key)

    def poll_physical(self) -> bool:
        """Called periodically from the GUI thread; recovers lost key-up events.

        Returns True when a forced release callback was dispatched.
        """
        if not self.running:
            return False
        with self._lock:
            spec = self.state.shortcut
            mode = self._activation_mode
        # Double-tap mode waits for Escape, so the trigger being up is irrelevant.
        # We still poll to recover lost key-ups of swallowed keys and the Esc key.
        if spec.kind == "right_alt":
            down = self._physical_down(VK_RMENU)
        elif spec.kind == "right_ctrl":
            down = self._physical_down(VK_RCONTROL)
        elif spec.kind == "ctrl_space":
            down = self._physical_down(VK_SPACE)
        else:
            down = self._physical_down(spec.vk)
        esc_down = self._physical_down(VK_ESCAPE)
        with self._lock:
            decision = self.state.poll_physical(down, esc_down)
        if decision is not None:
            if decision.action is not None:
                logger.warning("keyboard_hook_forced_release", extra={"shortcut": spec.id, "activation_mode": mode})
                self._execute(decision)
                return True
            self._execute(decision)
        return False
