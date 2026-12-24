"""Global shortcut definitions and the platform-independent hook state machine.

The state machine is deliberately pure Python so that key-down, auto-repeat,
key-up, combination cancellation and AltGr pass-through behaviour are covered
by automated tests without a physical keyboard.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable

# Windows virtual-key codes
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_SPACE = 0x20
VK_ESCAPE = 0x1B
VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79

ACTIVATION_HOLD = "hold"
ACTIVATION_DOUBLE_TAP_ESC = "double_tap_esc"
ACTIVATION_MODES = (ACTIVATION_HOLD, ACTIVATION_DOUBLE_TAP_ESC)
DEFAULT_ACTIVATION_MODE = ACTIVATION_HOLD
ACTIVATION_LABELS_FA = {
    ACTIVATION_HOLD: "نگه‌داشتن میانبر تا پایان صحبت (Push-to-Talk) — پیشنهادی",
    ACTIVATION_DOUBLE_TAP_ESC: "دو بار زدن میانبر برای شروع، Esc برای پایان",
}
DOUBLE_TAP_INTERVAL_SECONDS = 0.45
MAX_TAP_HOLD_SECONDS = 0.35

LLKHF_EXTENDED = 0x01
LLKHF_LOWER_IL_INJECTED = 0x02
LLKHF_INJECTED = 0x10

_MODIFIER_VKS = {
    VK_SHIFT, VK_CONTROL, VK_MENU, VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL,
    VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN,
}


class Action(str, Enum):
    PRESS = "press"
    RELEASE = "release"
    CANCEL = "cancel"


@dataclass(frozen=True)
class ShortcutSpec:
    id: str
    fa_label: str
    kind: str           # right_alt | right_ctrl | key | ctrl_space
    vk: int = 0
    trigger_scan: int = 0
    hint_fa: str = ""


SHORTCUTS: dict[str, ShortcutSpec] = {
    "right_alt": ShortcutSpec(
        id="right_alt", fa_label="Alt راست", kind="right_alt", vk=VK_RMENU, trigger_scan=0x38,
        hint_fa="کلید پیشنهادی؛ در برخی برنامه‌ها با AltGr تداخل دارد",
    ),
    "right_ctrl": ShortcutSpec(
        id="right_ctrl", fa_label="Ctrl راست", kind="right_ctrl", vk=VK_RCONTROL, trigger_scan=0x1D,
        hint_fa="جایگزین مناسب اگر Alt راست با برنامه‌ای تداخل داشت",
    ),
    "f8": ShortcutSpec(id="f8", fa_label="F8", kind="key", vk=VK_F8, hint_fa="بدون تداخل با چیدمان صفحه‌کلید"),
    "f9": ShortcutSpec(id="f9", fa_label="F9", kind="key", vk=VK_F9, hint_fa="بدون تداخل با چیدمان صفحه‌کلید"),
    "f10": ShortcutSpec(id="f10", fa_label="F10", kind="key", vk=VK_F10, hint_fa="بدون تداخل با چیدمان صفحه‌کلید"),
    "ctrl_space": ShortcutSpec(
        id="ctrl_space", fa_label="Ctrl + Space", kind="ctrl_space", vk=VK_SPACE, hint_fa="ترکیب کلاسیک میان‌بر گفتار",
    ),
}


def get_shortcut(shortcut_id: str | None) -> ShortcutSpec:
    return SHORTCUTS.get(shortcut_id or "right_alt", SHORTCUTS["right_alt"])


def shortcut_label_fa(shortcut_id: str | None) -> str:
    return get_shortcut(shortcut_id).fa_label


def normalize_activation_mode(mode: str | None) -> str:
    return mode if mode in ACTIVATION_MODES else DEFAULT_ACTIVATION_MODE


def activation_mode_label_fa(mode: str | None) -> str:
    return ACTIVATION_LABELS_FA[normalize_activation_mode(mode)]


def trigger_instruction_fa(shortcut_id: str | None, activation_mode: str | None) -> str:
    """One-sentence Persian usage instruction for the main window."""
    label = shortcut_label_fa(shortcut_id)
    if normalize_activation_mode(activation_mode) == ACTIVATION_HOLD:
        return f"«{label}» را نگه دارید، فارسی بگویید و رها کنید؛ متن به‌صورت خودکار تایپ می‌شود."
    return f"دو بار سریع «{label}» را بزنید، فارسی بگویید و برای پایان Esc را بزنید؛ متن به‌صورت خودکار تایپ می‌شود."


@dataclass(frozen=True)
class KeyModifiers:
    ctrl: bool = False
    shift: bool = False
    alt: bool = False
    win: bool = False


@dataclass(frozen=True)
class ReplayKey:
    """A non-trigger key that must be replayed after a cancelled AltGr combo."""
    vk: int
    scan: int
    extended: bool = False


@dataclass(frozen=True)
class HookDecision:
    suppress: bool = False
    action: Action | None = None
    replay: ReplayKey | None = None


def is_modifier_vk(vk: int) -> bool:
    return vk in _MODIFIER_VKS


def is_trigger_event(spec: ShortcutSpec, vk: int, flags: int) -> bool:
    ext = bool(flags & LLKHF_EXTENDED)
    kind = spec.kind
    if kind == "right_alt":
        return vk == VK_RMENU or (vk == VK_MENU and ext)
    if kind == "right_ctrl":
        return vk == VK_RCONTROL or (vk == VK_CONTROL and ext)
    if kind == "ctrl_space":
        return vk == VK_SPACE
    return vk == spec.vk


def modifiers_allow_trigger(spec: ShortcutSpec, mods: KeyModifiers) -> bool:
    kind = spec.kind
    if kind == "right_alt":
        # Alt itself is the trigger; Ctrl/Shift/Win mean this is a real combination.
        return not (mods.ctrl or mods.shift or mods.win)
    if kind == "right_ctrl":
        return not (mods.shift or mods.alt or mods.win)
    if kind == "ctrl_space":
        return mods.ctrl and not (mods.alt or mods.shift or mods.win)
    return not (mods.ctrl or mods.shift or mods.alt or mods.win)


class HookState:
    """Pure state machine for hold-to-talk shortcut handling."""

    def __init__(self, shortcut_id: str = "right_alt"):
        self._shortcut = get_shortcut(shortcut_id)
        self.active = False          # trigger held and PTT owns the key (recording)
        self.trigger_owned = False   # trigger key-down was suppressed; its key-up must be too
        self.trigger_held = False    # physical trigger key is down (seen by hook)

    @property
    def shortcut(self) -> ShortcutSpec:
        return self._shortcut

    def update_shortcut(self, shortcut_id: str) -> None:
        self.active = False
        self.trigger_owned = False
        self.trigger_held = False
        self._shortcut = get_shortcut(shortcut_id)

    def reset(self) -> None:
        self.active = False
        self.trigger_owned = False
        self.trigger_held = False

    def _is_trigger(self, vk: int, flags: int) -> bool:
        return is_trigger_event(self._shortcut, vk, flags)

    def _modifiers_allow_trigger(self, mods: KeyModifiers) -> bool:
        return modifiers_allow_trigger(self._shortcut, mods)

    def process(
        self,
        vk: int,
        scan: int,
        flags: int,
        is_down: bool,
        mods: KeyModifiers | None = None,
    ) -> HookDecision:
        mods = mods or KeyModifiers()
        # Never react to synthetic input (our own replay, automation, remote tools).
        if flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED):
            return HookDecision()
        trigger = self._is_trigger(vk, flags)

        if is_down:
            if trigger:
                if self.trigger_held:
                    # Auto-repeat while the trigger is held. Swallow it so it can
                    # never start a second recording or reach the target app.
                    return HookDecision(suppress=True)
                self.trigger_held = True
                if not self._modifiers_allow_trigger(mods):
                    # Part of a normal Windows shortcut (e.g. Ctrl+RightAlt+...):
                    # do not claim the key at all.
                    return HookDecision()
                self.active = True
                self.trigger_owned = True
                return HookDecision(suppress=True, action=Action.PRESS)

            if self.active:
                # Another key was pressed while the PTT trigger was held.
                self.active = False
                kind = self._shortcut.kind
                if kind == "right_alt" and not is_modifier_vk(vk):
                    # Likely an AltGr character combination. Swallow this key
                    # briefly and replay RightAlt+key so the layout still works.
                    self.trigger_owned = False
                    replay = ReplayKey(vk=vk, scan=scan, extended=bool(flags & LLKHF_EXTENDED))
                    return HookDecision(suppress=True, action=Action.CANCEL, replay=replay)
                # Modifier or non-AltGr shortcut: cancel PTT and let the key work.
                return HookDecision(suppress=False, action=Action.CANCEL)
            return HookDecision()

        # Key-up
        if trigger:
            self.trigger_held = False
            if self.active:
                self.active = False
                self.trigger_owned = False
                return HookDecision(suppress=True, action=Action.RELEASE)
            if self.trigger_owned:
                # PTT was cancelled by another key; swallow the original trigger up.
                self.trigger_owned = False
                return HookDecision(suppress=True)
        return HookDecision()

    @property
    def activation_mode(self) -> str:
        return ACTIVATION_HOLD

    def finish_interaction(self) -> None:
        """Called when the controller ends recording (key-up already handled here)."""

    def poll_physical(self, trigger_down: bool, escape_down: bool = False) -> HookDecision | None:
        # Never force-release based on GetAsyncKeyState: on some layouts/drivers
        # (notably Right Alt/AltGr) the physical key reads as up while it is held,
        # which caused repeated start/force-release loops. The low-level key-up
        # event is authoritative; a truly lost key-up is bounded by the 10-minute
        # recording limit.
        return None

    def state_dict(self) -> dict[str, bool | str]:
        return {
            "shortcut": self._shortcut.id,
            "activation_mode": ACTIVATION_HOLD,
            "active": self.active,
            "trigger_owned": self.trigger_owned,
            "trigger_held": self.trigger_held,
        }


class DoubleTapEscState:
    """Double-tap the shortcut to start recording; press Escape to finish.

    Holding the shortcut never starts recording and auto-repeat is swallowed.
    Normative use does not depend on key-up timing, which avoids the accidental
    repeated start/keyboard-mashing behavior of hold-to-talk.
    """

    def __init__(
        self,
        shortcut_id: str = "right_alt",
        *,
        double_tap_interval: float = DOUBLE_TAP_INTERVAL_SECONDS,
        max_tap_hold: float = MAX_TAP_HOLD_SECONDS,
        clock: Callable[[], float] | None = None,
    ):
        self._shortcut = get_shortcut(shortcut_id)
        self.double_tap_interval = max(0.1, float(double_tap_interval))
        self.max_tap_hold = max(0.05, float(max_tap_hold))
        self._clock = clock or time.monotonic
        self.active = False          # recording is active (until Escape)
        self.pending = False         # first valid tap finished; waiting for the second
        self.pending_since = 0.0
        self.trigger_held = False
        self.trigger_owned = False
        self.press_started = 0.0
        self.esc_owned = False

    @property
    def shortcut(self) -> ShortcutSpec:
        return self._shortcut

    @property
    def activation_mode(self) -> str:
        return ACTIVATION_DOUBLE_TAP_ESC

    def update_shortcut(self, shortcut_id: str) -> None:
        self.reset()
        self._shortcut = get_shortcut(shortcut_id)

    def reset(self) -> None:
        self.active = False
        self.pending = False
        self.pending_since = 0.0
        self.trigger_held = False
        self.trigger_owned = False
        self.press_started = 0.0
        self.esc_owned = False

    def finish_interaction(self) -> None:
        # Recording ended (Escape, auto-stop, error...). Keep any Esc ownership
        # so a physically held Escape key cannot leak auto-repeat to the target.
        self.active = False
        self.pending = False

    def _pending_expired(self, now: float) -> bool:
        return self.pending and (now - self.pending_since) > self.double_tap_interval

    def process(
        self,
        vk: int,
        scan: int,
        flags: int,
        is_down: bool,
        mods: KeyModifiers | None = None,
    ) -> HookDecision:
        mods = mods or KeyModifiers()
        if flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED):
            return HookDecision()
        now = self._now()
        if self._pending_expired(now):
            self.pending = False

        if is_down:
            if vk == VK_ESCAPE:
                if self.active:
                    self.active = False
                    self.pending = False
                    self.esc_owned = True
                    # A trigger tap still physically held when Esc stopped the
                    # recording must not later count as a new first tap.
                    self.press_started = -1.0e12
                    return HookDecision(suppress=True, action=Action.RELEASE)
                if self.esc_owned:
                    # Auto-repeat of a held Escape after it already stopped recording.
                    return HookDecision(suppress=True)
                self.pending = False
                return HookDecision()

            if is_trigger_event(self._shortcut, vk, flags):
                if self.trigger_held:
                    # Auto-repeat of a held trigger: never starts/restarts anything.
                    return HookDecision(suppress=True) if self.trigger_owned else HookDecision()
                self.trigger_held = True
                if not modifiers_allow_trigger(self._shortcut, mods):
                    # Ctrl/Shift/Win + trigger belongs to Windows/the active app.
                    self.trigger_owned = False
                    return HookDecision()
                self.trigger_owned = True
                self.press_started = now
                if self.active:
                    # Extra shortcut taps during recording are swallowed, never restart it.
                    self.pending = False
                    return HookDecision(suppress=True)
                if self.pending and (now - self.pending_since) <= self.double_tap_interval:
                    self.pending = False
                    self.active = True
                    return HookDecision(suppress=True, action=Action.PRESS)
                # First tap begins here; it only becomes pending after a short key-up.
                self.pending = False
                return HookDecision(suppress=True)

            # Any other key cancels a waiting first-tap window.
            self.pending = False
            if not self.active and self.trigger_held and self.trigger_owned and not is_modifier_vk(vk):
                # A swallowed first tap is being combined with another key:
                # treat it as an AltGr-style combination and hand it to the target.
                self.trigger_owned = False
                if self._shortcut.kind == "right_alt":
                    replay = ReplayKey(vk=vk, scan=scan, extended=bool(flags & LLKHF_EXTENDED))
                    return HookDecision(suppress=True, replay=replay)
            return HookDecision()

        # Key-up
        if vk == VK_ESCAPE:
            if self.esc_owned:
                self.esc_owned = False
                return HookDecision(suppress=True)
            return HookDecision()

        if is_trigger_event(self._shortcut, vk, flags):
            if not self.trigger_held:
                return HookDecision()
            self.trigger_held = False
            owned = self.trigger_owned
            self.trigger_owned = False
            if not owned:
                return HookDecision()
            if self.active:
                # Second-tap key-up (or extra tap during recording): stay in recording.
                return HookDecision(suppress=True)
            if (now - self.press_started) <= self.max_tap_hold:
                self.pending = True
                self.pending_since = now
            else:
                # Holding the shortcut is intentionally inert: no start, no pending.
                self.pending = False
            return HookDecision(suppress=True)
        return HookDecision()

    def force_release_if_up(self, physically_down: bool) -> HookDecision | None:
        # Unlike hold-to-talk, releasing the trigger never stops recording.
        return None

    def poll_physical(self, trigger_down: bool, escape_down: bool = False) -> HookDecision | None:
        # Recover lost key-ups for our swallowed keys so they cannot get stuck.
        if self.trigger_held and not trigger_down:
            self.trigger_held = False
            self.trigger_owned = False
        if self.esc_owned and not escape_down:
            self.esc_owned = False
        return None

    def state_dict(self) -> dict[str, bool | float | str]:
        return {
            "shortcut": self._shortcut.id,
            "activation_mode": ACTIVATION_DOUBLE_TAP_ESC,
            "active": self.active,
            "pending": self.pending,
            "pending_since": self.pending_since,
            "trigger_owned": self.trigger_owned,
            "trigger_held": self.trigger_held,
            "esc_owned": self.esc_owned,
        }

    def _now(self) -> float:
        return float(self._clock())


def create_hook_state(
    shortcut_id: str = "right_alt",
    activation_mode: str = DEFAULT_ACTIVATION_MODE,
    clock: Callable[[], float] | None = None,
):
    """Build the state machine for the configured interaction mode."""
    if normalize_activation_mode(activation_mode) == ACTIVATION_HOLD:
        return HookState(shortcut_id)
    return DoubleTapEscState(shortcut_id, clock=clock)
