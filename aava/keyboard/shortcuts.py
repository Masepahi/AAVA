"""Global shortcut definitions and the platform-independent hook state machine.

The state machine is deliberately pure Python so that key-down, auto-repeat,
key-up, combination cancellation and AltGr pass-through behaviour are covered
by automated tests without a physical keyboard.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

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
VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79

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
        ext = bool(flags & LLKHF_EXTENDED)
        kind = self._shortcut.kind
        if kind == "right_alt":
            return vk == VK_RMENU or (vk == VK_MENU and ext)
        if kind == "right_ctrl":
            return vk == VK_RCONTROL or (vk == VK_CONTROL and ext)
        if kind == "ctrl_space":
            return vk == VK_SPACE
        return vk == self._shortcut.vk

    def _modifiers_allow_trigger(self, mods: KeyModifiers) -> bool:
        kind = self._shortcut.kind
        if kind == "right_alt":
            # Alt itself is the trigger; Ctrl/Shift/Win mean this is a real combination.
            return not (mods.ctrl or mods.shift or mods.win)
        if kind == "right_ctrl":
            return not (mods.shift or mods.alt or mods.win)
        if kind == "ctrl_space":
            return mods.ctrl and not (mods.alt or mods.shift or mods.win)
        return not (mods.ctrl or mods.shift or mods.alt or mods.win)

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

    def force_release_if_up(self, physically_down: bool) -> HookDecision | None:
        """Watchdog: if Windows lost the key-up, finish PTT anyway."""
        if self.active and not physically_down:
            self.active = False
            self.trigger_held = False
            self.trigger_owned = False
            return HookDecision(suppress=False, action=Action.RELEASE)
        return None

    def state_dict(self) -> dict[str, bool | str]:
        return {
            "shortcut": self._shortcut.id,
            "active": self.active,
            "trigger_owned": self.trigger_owned,
            "trigger_held": self.trigger_held,
        }
