# -*- coding: utf-8 -*-
"""Global shortcut state-machine tests (key-down/up, repeat, combos, AltGr replay)."""
from __future__ import annotations

import os
import threading

import pytest

from aava.keyboard.shortcuts import (
    Action,
    HookDecision,
    HookState,
    KeyModifiers,
    LLKHF_EXTENDED,
    LLKHF_INJECTED,
    LLKHF_LOWER_IL_INJECTED,
    ReplayKey,
    SHORTCUTS,
    get_shortcut,
    shortcut_label_fa,
    VK_CONTROL,
    VK_F8,
    VK_F9,
    VK_F10,
    VK_LCONTROL,
    VK_LMENU,
    VK_LWIN,
    VK_MENU,
    VK_RCONTROL,
    VK_RMENU,
    VK_SHIFT,
    VK_SPACE,
)

EXT = LLKHF_EXTENDED


def alt_down(state: HookState, mods: KeyModifiers | None = None) -> HookDecision:
    return state.process(VK_RMENU, 0x38, EXT, True, mods)


def alt_up(state: HookState, mods: KeyModifiers | None = None) -> HookDecision:
    return state.process(VK_RMENU, 0x38, EXT, False, mods)


# ---------------------------------------------------------------------------
# Right Alt (default)
# ---------------------------------------------------------------------------
def test_right_alt_press_and_release():
    s = HookState("right_alt")
    d = alt_down(s)
    assert d == HookDecision(suppress=True, action=Action.PRESS)
    assert s.active and s.trigger_owned and s.trigger_held
    up = alt_up(s)
    assert up == HookDecision(suppress=True, action=Action.RELEASE)
    assert not s.active and not s.trigger_owned and not s.trigger_held


def test_right_alt_detected_from_generic_menu_plus_extended_flag():
    s = HookState("right_alt")
    d = s.process(VK_MENU, 0x38, EXT, True, KeyModifiers())
    assert d.suppress and d.action == Action.PRESS
    up = s.process(VK_MENU, 0x38, EXT, False, KeyModifiers())
    assert up.suppress and up.action == Action.RELEASE


def test_left_alt_is_never_the_right_alt_shortcut():
    s = HookState("right_alt")
    down = s.process(VK_MENU, 0x38, 0, True, KeyModifiers())
    up = s.process(VK_MENU, 0x38, 0, False, KeyModifiers())
    left = s.process(VK_LMENU, 0x38, 0, True, KeyModifiers())
    assert not down.suppress and down.action is None
    assert not up.suppress and up.action is None
    assert not left.suppress and left.action is None
    assert not s.active


def test_auto_repeat_does_not_start_second_recording():
    s = HookState("right_alt")
    first = alt_down(s)
    repeats = [alt_down(s) for _ in range(5)]
    assert first.action == Action.PRESS
    assert all(r.suppress and r.action is None for r in repeats)
    up = alt_up(s)
    assert up.action == Action.RELEASE
    # Pressing again starts a fresh recording.
    again = alt_down(s)
    assert again.action == Action.PRESS


@pytest.mark.parametrize(
    "mods",
    [
        KeyModifiers(ctrl=True),
        KeyModifiers(shift=True),
        KeyModifiers(win=True),
        KeyModifiers(ctrl=True, shift=True),
        KeyModifiers(ctrl=True, alt=True),
    ],
)
def test_right_alt_with_other_modifiers_is_not_claimed(mods):
    s = HookState("right_alt")
    down = alt_down(s, mods)
    assert down == HookDecision()
    assert not s.active
    # Auto-repeat while the physical key stays down is swallowed but still cannot start PTT.
    repeat = alt_down(s, mods)
    assert repeat.suppress and repeat.action is None and not s.active
    up = alt_up(s, mods)
    assert up == HookDecision()
    assert not s.trigger_held


def test_altgr_character_combo_cancels_recording_and_replays_right_alt():
    s = HookState("right_alt")
    assert alt_down(s).action == Action.PRESS
    # User presses "e" while holding Right Alt: this is an AltGr combination.
    combo = s.process(0x45, 0x12, 0, True, KeyModifiers())
    assert combo.suppress is True
    assert combo.action == Action.CANCEL
    assert combo.replay == ReplayKey(vk=0x45, scan=0x12, extended=False)
    assert not s.active and not s.trigger_owned
    # The key-up for "e" and the physical Right Alt key-up must reach the target app.
    assert s.process(0x45, 0x12, 0, False, KeyModifiers()) == HookDecision()
    assert alt_up(s) == HookDecision()


def test_extended_altgr_combo_replay_carries_extended_flag():
    s = HookState("right_alt")
    alt_down(s)
    combo = s.process(0x2E, 0x53, EXT, True, KeyModifiers())
    assert combo.action == Action.CANCEL
    assert combo.replay == ReplayKey(vk=0x2E, scan=0x53, extended=True)


def test_modifier_key_during_ptt_cancels_without_replay_or_suppression():
    s = HookState("right_alt")
    alt_down(s)
    shift = s.process(VK_SHIFT, 0x2A, 0, True, KeyModifiers())
    assert shift.suppress is False
    assert shift.action == Action.CANCEL
    assert shift.replay is None
    assert not s.active
    # The pending Right Alt key-up is still swallowed so the app doesn't see a stuck Alt.
    assert s.trigger_owned
    up = alt_up(s)
    assert up.suppress is True and up.action is None
    assert not s.trigger_owned


def test_cancel_then_release_does_not_emit_release_action():
    s = HookState("right_alt")
    alt_down(s)
    s.process(0x41, 0x1E, 0, True, KeyModifiers())
    up = alt_up(s)
    assert up == HookDecision(suppress=False, action=None)


def test_release_without_press_is_ignored():
    s = HookState("right_alt")
    assert alt_up(s) == HookDecision()
    assert not s.active


# ---------------------------------------------------------------------------
# Right Ctrl, function keys, Ctrl+Space
# ---------------------------------------------------------------------------
def test_right_ctrl_shortcut_and_left_ctrl_rejection():
    s = HookState("right_ctrl")
    left = s.process(VK_CONTROL, 0x1D, 0, True, KeyModifiers())
    assert not left.suppress and left.action is None
    down = s.process(VK_RCONTROL, 0x1D, EXT, True, KeyModifiers())
    assert down.suppress and down.action == Action.PRESS
    repeat = s.process(VK_RCONTROL, 0x1D, EXT, True, KeyModifiers())
    assert repeat.suppress and repeat.action is None
    up = s.process(VK_RCONTROL, 0x1D, EXT, False, KeyModifiers())
    assert up.suppress and up.action == Action.RELEASE


def test_right_ctrl_cancel_by_letter_has_no_replay():
    s = HookState("right_ctrl")
    s.process(VK_RCONTROL, 0x1D, EXT, True, KeyModifiers())
    other = s.process(0x43, 0x2E, 0, True, KeyModifiers())
    assert other.suppress is False
    assert other.action == Action.CANCEL
    assert other.replay is None
    # Right Ctrl key-up must still be swallowed.
    up = s.process(VK_RCONTROL, 0x1D, EXT, False, KeyModifiers())
    assert up.suppress is True and up.action is None


@pytest.mark.parametrize("vk,sid", [(VK_F8, "f8"), (VK_F9, "f9"), (VK_F10, "f10")])
def test_function_key_shortcuts(vk, sid):
    s = HookState(sid)
    down = s.process(vk, 0x40, 0, True, KeyModifiers())
    assert down.suppress and down.action == Action.PRESS
    repeat = s.process(vk, 0x40, 0, True, KeyModifiers())
    assert repeat.suppress and repeat.action is None
    up = s.process(vk, 0x40, 0, False, KeyModifiers())
    assert up.suppress and up.action == Action.RELEASE


def test_function_key_with_ctrl_is_a_normal_windows_shortcut_not_ptt():
    s = HookState("f8")
    d = s.process(VK_F8, 0x40, 0, True, KeyModifiers(ctrl=True))
    assert d == HookDecision()
    assert not s.active
    s.process(VK_F8, 0x40, 0, False, KeyModifiers(ctrl=True))


def test_ctrl_space_requires_ctrl_and_triggers_once():
    s = HookState("ctrl_space")
    plain = s.process(VK_SPACE, 0x39, 0, True, KeyModifiers())
    assert plain == HookDecision()
    s.process(VK_SPACE, 0x39, 0, False, KeyModifiers())
    down = s.process(VK_SPACE, 0x39, 0, True, KeyModifiers(ctrl=True))
    assert down.suppress and down.action == Action.PRESS
    repeat = s.process(VK_SPACE, 0x39, 0, True, KeyModifiers(ctrl=True))
    assert repeat.suppress and repeat.action is None
    up = s.process(VK_SPACE, 0x39, 0, False, KeyModifiers(ctrl=True))
    assert up.suppress and up.action == Action.RELEASE


def test_ctrl_space_rejects_alt_or_shift_combinations():
    for mods in (KeyModifiers(ctrl=True, alt=True), KeyModifiers(ctrl=True, shift=True), KeyModifiers(ctrl=True, win=True)):
        s = HookState("ctrl_space")
        down = s.process(VK_SPACE, 0x39, 0, True, mods)
        assert down == HookDecision()
        up = s.process(VK_SPACE, 0x39, 0, False, mods)
        assert up == HookDecision()


def test_ctrl_space_cancel_passes_other_key_and_swallows_later_space_release():
    s = HookState("ctrl_space")
    s.process(VK_SPACE, 0x39, 0, True, KeyModifiers(ctrl=True))
    other = s.process(0x41, 0x1E, 0, True, KeyModifiers(ctrl=True))
    assert other.suppress is False and other.action == Action.CANCEL
    assert s.trigger_held  # space physically still down
    # Auto-repeat of space must not start a second PTT and must be swallowed.
    repeat = s.process(VK_SPACE, 0x39, 0, True, KeyModifiers(ctrl=True))
    assert repeat.suppress and repeat.action is None
    assert not s.active
    up = s.process(VK_SPACE, 0x39, 0, False, KeyModifiers(ctrl=True))
    assert up.suppress is True and up.action is None


# ---------------------------------------------------------------------------
# Injected input, watchdog, updates
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("flag", [LLKHF_INJECTED, LLKHF_LOWER_IL_INJECTED, LLKHF_INJECTED | LLKHF_EXTENDED])
def test_injected_events_never_trigger_or_change_state(flag):
    s = HookState("right_alt")
    down = s.process(VK_RMENU, 0x38, flag, True, KeyModifiers())
    assert down == HookDecision()
    assert not s.active and not s.trigger_held
    assert alt_down(s).action == Action.PRESS
    injected_up = s.process(VK_RMENU, 0x38, flag, False, KeyModifiers())
    assert injected_up == HookDecision()
    assert s.active  # still waiting for the real key-up
    assert alt_up(s).action == Action.RELEASE


def test_force_release_if_up_recovers_from_lost_keyup():
    s = HookState("right_alt")
    alt_down(s)
    assert s.force_release_if_up(True) is None
    assert s.active
    forced = s.force_release_if_up(False)
    assert forced is not None and forced.action == Action.RELEASE
    assert not s.active and not s.trigger_owned and not s.trigger_held
    assert s.force_release_if_up(False) is None
    # A late physical key-up after forced release is passed through harmlessly.
    assert alt_up(s) == HookDecision()


def test_update_shortcut_resets_active_state():
    s = HookState("right_alt")
    alt_down(s)
    s.update_shortcut("f9")
    assert not s.active and not s.trigger_owned and not s.trigger_held
    assert s.shortcut.id == "f9"
    d = s.process(VK_F9, 0x40, 0, True, KeyModifiers())
    assert d.action == Action.PRESS


def test_shortcut_catalog_labels_are_persian_and_default_is_right_alt():
    assert get_shortcut(None).id == "right_alt"
    assert get_shortcut("does-not-exist").id == "right_alt"
    assert "right_alt" in SHORTCUTS and len(SHORTCUTS) >= 5
    assert shortcut_label_fa("right_alt") == "Alt راست"
    assert shortcut_label_fa("ctrl_space") == "Ctrl + Space"
    for spec in SHORTCUTS.values():
        assert spec.fa_label


# ---------------------------------------------------------------------------
# Real hook installation lifecycle
# ---------------------------------------------------------------------------
@pytest.mark.skipif(os.name != "nt", reason="Windows low-level keyboard hook")
def test_keyboard_hook_installs_polls_and_stops_cleanly():
    from aava.keyboard.hook import KeyboardHook

    events: list[str] = []
    hook = KeyboardHook(
        "right_alt",
        on_press=lambda: events.append("press"),
        on_release=lambda: events.append("release"),
        on_cancel=lambda: events.append("cancel"),
    )
    hook.start()
    try:
        assert hook.running
        assert hook.poll_physical() is False
        hook.update_shortcut("f9")
        assert hook.state.shortcut.id == "f9"
        hook.update_shortcut("right_alt")
        # No real key was pressed, so no callbacks may have fired.
        assert events == []
    finally:
        hook.stop()
    assert not hook.running


@pytest.mark.skipif(os.name != "nt", reason="Windows low-level keyboard hook")
def test_keyboard_hook_can_restart_with_replay_callback():
    from aava.keyboard.hook import KeyboardHook

    hook = KeyboardHook("right_alt", replay_func=lambda *_: None)
    for _ in range(2):
        hook.start()
        assert hook.running
        hook.stop()
        assert not hook.running
