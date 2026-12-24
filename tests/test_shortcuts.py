# -*- coding: utf-8 -*-
"""Global shortcut state-machine tests (key-down/up, repeat, combos, AltGr replay)."""
from __future__ import annotations

import os
import threading

import pytest

from aava.keyboard.shortcuts import (
    ACTIVATION_DOUBLE_TAP_ESC,
    ACTIVATION_HOLD,
    ACTIVATION_LABELS_FA,
    ACTIVATION_MODES,
    DEFAULT_ACTIVATION_MODE,
    Action,
    DoubleTapEscState,
    HookDecision,
    HookState,
    KeyModifiers,
    LLKHF_EXTENDED,
    LLKHF_INJECTED,
    LLKHF_LOWER_IL_INJECTED,
    ReplayKey,
    SHORTCUTS,
    VK_CONTROL,
    VK_ESCAPE,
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
    activation_mode_label_fa,
    create_hook_state,
    get_shortcut,
    shortcut_label_fa,
    trigger_instruction_fa,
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


def test_watchdog_never_force_releases_hold_recording_from_async_state():
    # Regression: on some layouts/drivers GetAsyncKeyState reads Right Alt as up
    # while it is still held. Polling must not stop the recording (that caused
    # the old repeated start/force-release loop); the real key-up still stops it.
    s = HookState("right_alt")
    alt_down(s)
    assert s.poll_physical(False) is None
    assert s.poll_physical(False) is None
    assert s.active and s.trigger_held  # still waiting for the real key-up
    up = alt_up(s)
    assert up.action == Action.RELEASE
    assert not s.active and not s.trigger_owned and not s.trigger_held
    assert s.poll_physical(False) is None
    # A late physical key-up after a lost key-up is passed through harmlessly.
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


# ---------------------------------------------------------------------------
# Double-tap to start, Escape to finish (new default mode)
# ---------------------------------------------------------------------------
class FakeClock:
    def __init__(self, now: float = 100.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def dt_state(shortcut_id: str = "right_alt", clock: FakeClock | None = None, **kwargs) -> tuple[DoubleTapEscState, FakeClock]:
    clock = clock or FakeClock()
    return DoubleTapEscState(shortcut_id, clock=clock, **kwargs), clock


def tap(state: DoubleTapEscState, clock: FakeClock, *, vk: int = VK_RMENU, flags: int = EXT,
        mods: KeyModifiers | None = None, hold: float = 0.08) -> tuple[HookDecision, HookDecision]:
    mods = mods or KeyModifiers()
    down = state.process(vk, 0x38, flags, True, mods)
    clock.advance(hold)
    up = state.process(vk, 0x38, flags, False, mods)
    return down, up


def double_tap(state: DoubleTapEscState, clock: FakeClock, *, vk: int = VK_RMENU,
               flags: int = EXT, mods: KeyModifiers | None = None, gap: float = 0.12) -> HookDecision:
    clock.advance(gap)
    down = state.process(vk, 0x38, flags, True, mods)
    clock.advance(0.07)
    up = state.process(vk, 0x38, flags, False, mods)
    assert up.suppress and up.action is None
    return down


def test_double_tap_press_starts_and_escape_stops_recording():
    s, clock = dt_state()
    first_down, first_up = tap(s, clock)
    assert first_down == HookDecision(suppress=True)
    assert first_up == HookDecision(suppress=True)
    assert s.pending and not s.active

    second_down = double_tap(s, clock)
    assert second_down == HookDecision(suppress=True, action=Action.PRESS)
    assert s.active and not s.pending
    # The recording continues after the shortcut keys are released.
    clock.advance(3.0)
    assert s.active

    esc_down = s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers())
    assert esc_down == HookDecision(suppress=True, action=Action.RELEASE)
    assert not s.active and s.esc_owned
    # Escape auto-repeat and its key-up are swallowed and never stop twice.
    assert s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers()) == HookDecision(suppress=True)
    assert s.process(VK_ESCAPE, 0x01, 0, False, KeyModifiers()) == HookDecision(suppress=True)
    assert not s.esc_owned
    # Later Escape presses behave normally again.
    assert s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers()) == HookDecision()
    assert s.process(VK_ESCAPE, 0x01, 0, False, KeyModifiers()) == HookDecision()


def test_single_tap_never_starts_recording():
    s, clock = dt_state()
    down, up = tap(s, clock)
    assert down.action is None and up.action is None
    assert down.suppress and up.suppress
    assert s.pending and not s.active
    # Waiting longer than the double-tap window expires the pending first tap.
    clock.advance(s.double_tap_interval + 0.01)
    down, up = tap(s, clock)
    assert down.action is None and up.action is None and not s.active
    assert s.pending  # this tap becomes the new first tap


def test_holding_shortcut_never_starts_recording_or_repeats():
    s, clock = dt_state()
    first = s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers())
    assert first == HookDecision(suppress=True)
    clock.advance(0.2)
    repeats = [s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers()) for _ in range(20)]
    assert all(r == HookDecision(suppress=True) for r in repeats)
    assert all(r.action is None for r in repeats)
    clock.advance(1.5)  # held much longer than max_tap_hold
    up = s.process(VK_RMENU, 0x38, EXT, False, KeyModifiers())
    assert up == HookDecision(suppress=True)
    assert not s.active and not s.pending
    # Releasing a long hold does not arm the second-tap window.
    down2 = s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers())
    assert down2.action is None
    clock.advance(0.05)
    up2 = s.process(VK_RMENU, 0x38, EXT, False, KeyModifiers())
    assert up2.action is None and s.pending and not s.active


def test_slow_double_tap_requires_a_third_tap_or_new_pair():
    s, clock = dt_state()
    tap(s, clock)
    clock.advance(s.double_tap_interval + 0.05)
    # Second tap arrives too late: it is only a new first tap.
    down, up = tap(s, clock)
    assert down.action is None and up.action is None and not s.active
    assert s.pending
    # A third tap inside the window of the second starts recording.
    third = double_tap(s, clock, gap=0.05)
    assert third.action == Action.PRESS and s.active


def test_double_tap_interval_boundary_is_inclusive_and_customizable():
    s, clock = dt_state(double_tap_interval=0.3, max_tap_hold=0.2)
    tap(s, clock, hold=0.05)
    clock.advance(0.3)
    down = s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers())
    assert down.action == Action.PRESS and s.active


def test_two_taps_each_held_too_long_do_not_trigger():
    s, clock = dt_state()
    tap(s, clock, hold=0.5)
    assert not s.pending
    tap(s, clock, hold=0.5)
    assert not s.pending and not s.active


def test_extra_shortcut_taps_during_recording_are_swallowed_and_never_restart():
    s, clock = dt_state()
    tap(s, clock)
    clock.advance(0.1)
    assert double_tap(s, clock, gap=0.0).action == Action.PRESS
    assert s.active
    actions = []
    for _ in range(3):
        d, u = tap(s, clock, hold=0.05)
        assert d.suppress and u.suppress
        actions.extend([d.action, u.action])
        clock.advance(0.1)
    assert actions == [None] * 6
    assert s.active


def test_other_keys_pass_through_while_recording():
    s, clock = dt_state()
    tap(s, clock)
    double_tap(s, clock)
    assert s.active
    letter_down = s.process(0x41, 0x1E, 0, True, KeyModifiers())
    letter_up = s.process(0x41, 0x1E, 0, False, KeyModifiers())
    assert letter_down == HookDecision() and letter_up == HookDecision()
    assert s.active
    esc = s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers())
    assert esc.action == Action.RELEASE


def test_key_pressed_while_second_tap_still_held_does_not_replay_or_cancel():
    s, clock = dt_state()
    tap(s, clock)
    clock.advance(0.1)
    down = s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers())
    assert down.action == Action.PRESS and s.active and s.trigger_held
    other = s.process(0x41, 0x1E, 0, True, KeyModifiers())
    assert other == HookDecision()  # plain key, no AltGr replay while recording
    assert s.active
    up_other = s.process(0x41, 0x1E, 0, False, KeyModifiers())
    assert up_other == HookDecision()
    up_trigger = s.process(VK_RMENU, 0x38, EXT, False, KeyModifiers())
    assert up_trigger == HookDecision(suppress=True)
    assert s.active and not s.trigger_held


def test_escape_pressed_while_second_tap_still_held_does_not_arm_pending():
    s, clock = dt_state()
    tap(s, clock)
    clock.advance(0.1)
    assert s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers()).action == Action.PRESS
    esc = s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers())
    assert esc.action == Action.RELEASE and not s.active
    trigger_up = s.process(VK_RMENU, 0x38, EXT, False, KeyModifiers())
    assert trigger_up.suppress and trigger_up.action is None
    assert not s.pending and not s.active
    assert s.process(VK_ESCAPE, 0x01, 0, False, KeyModifiers()) == HookDecision(suppress=True)
    # The next single tap is a fresh first tap, not an accidental second tap.
    d, u = tap(s, clock)
    assert d.action is None and u.action is None and s.pending and not s.active


def test_letter_after_completed_first_tap_cancels_pending_and_passes_through():
    s, clock = dt_state()
    tap(s, clock)
    assert s.pending
    clock.advance(0.05)
    letter = s.process(0x41, 0x1E, 0, True, KeyModifiers())
    assert letter == HookDecision()
    assert not s.pending and not s.active
    assert s.process(0x41, 0x1E, 0, False, KeyModifiers()) == HookDecision()
    # Next trigger tap is a first tap again, cannot start recording.
    d, u = tap(s, clock)
    assert d.action is None and u.action is None and not s.active


def test_altgr_combination_on_first_tap_is_replayed_safely():
    s, clock = dt_state()
    down = s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers())
    assert down == HookDecision(suppress=True)
    clock.advance(0.05)
    combo = s.process(0x51, 0x10, 0, True, KeyModifiers())
    assert combo == HookDecision(suppress=True, replay=ReplayKey(vk=0x51, scan=0x10, extended=False))
    assert not s.active and not s.pending and not s.trigger_owned
    # Physical key-ups reach the target normally after the replay.
    assert s.process(0x51, 0x10, 0, False, KeyModifiers()) == HookDecision()
    assert s.process(VK_RMENU, 0x38, EXT, False, KeyModifiers()) == HookDecision()
    # Later double tap works normally.
    tap(s, clock)
    assert double_tap(s, clock).action == Action.PRESS


def test_escape_while_idle_passes_through_and_clears_pending():
    s, clock = dt_state()
    tap(s, clock)
    assert s.pending
    esc_down = s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers())
    esc_up = s.process(VK_ESCAPE, 0x01, 0, False, KeyModifiers())
    assert esc_down == HookDecision() and esc_up == HookDecision()
    assert not s.pending and not s.active


@pytest.mark.parametrize("mods", [
    KeyModifiers(ctrl=True), KeyModifiers(shift=True), KeyModifiers(win=True),
    KeyModifiers(ctrl=True, shift=True),
])
def test_right_alt_with_modifiers_is_a_normal_shortcut_not_double_tap(mods):
    s, clock = dt_state()
    down = s.process(VK_RMENU, 0x38, EXT, True, mods)
    assert down == HookDecision()
    clock.advance(0.05)
    up = s.process(VK_RMENU, 0x38, EXT, False, mods)
    assert up == HookDecision()
    assert not s.pending and not s.active and not s.trigger_held
    # A plain double tap after the combo works.
    tap(s, clock)
    assert double_tap(s, clock).action == Action.PRESS


def test_double_tap_with_function_key_and_right_ctrl():
    for sid, vk, flags in (("f8", VK_F8, 0), ("right_ctrl", VK_RCONTROL, EXT)):
        s, clock = dt_state(sid)
        d1, u1 = tap(s, clock, vk=vk, flags=flags)
        assert d1.action is None and u1.action is None and s.pending
        d2 = double_tap(s, clock, vk=vk, flags=flags, gap=0.1)
        assert d2.action == Action.PRESS and s.active
        esc = s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers())
        assert esc.action == Action.RELEASE and not s.active


def test_double_tap_ctrl_space_requires_ctrl_on_both_presses():
    s, clock = dt_state("ctrl_space")
    ctrl = KeyModifiers(ctrl=True)
    plain = s.process(VK_SPACE, 0x39, 0, True, KeyModifiers())
    assert plain == HookDecision()
    assert s.process(VK_SPACE, 0x39, 0, False, KeyModifiers()) == HookDecision()
    assert not s.pending
    d1 = s.process(VK_SPACE, 0x39, 0, True, ctrl)
    clock.advance(0.05)
    u1 = s.process(VK_SPACE, 0x39, 0, False, ctrl)
    assert d1.suppress and u1.suppress and s.pending
    clock.advance(0.1)
    d2 = s.process(VK_SPACE, 0x39, 0, True, ctrl)
    clock.advance(0.05)
    u2 = s.process(VK_SPACE, 0x39, 0, False, ctrl)
    assert d2.action == Action.PRESS and u2.suppress and s.active
    assert s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers()).action == Action.RELEASE


@pytest.mark.parametrize("flag", [LLKHF_INJECTED, LLKHF_LOWER_IL_INJECTED, LLKHF_INJECTED | LLKHF_EXTENDED])
def test_injected_events_never_start_or_stop_double_tap_recording(flag):
    s, clock = dt_state()
    assert s.process(VK_RMENU, 0x38, flag, True, KeyModifiers()) == HookDecision()
    assert s.process(VK_RMENU, 0x38, flag, False, KeyModifiers()) == HookDecision()
    assert not s.pending and not s.active
    tap(s, clock)
    clock.advance(0.1)
    assert s.process(VK_RMENU, 0x38, flag, True, KeyModifiers()) == HookDecision()
    assert not s.active
    assert s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers()).action == Action.PRESS
    assert s.active
    # Injected Escape cannot stop real recording.
    assert s.process(VK_ESCAPE, 0x01, flag, True, KeyModifiers()) == HookDecision()
    assert s.active and not s.esc_owned
    assert s.process(VK_ESCAPE, 0x01, flag, False, KeyModifiers()) == HookDecision()


def test_watchdog_poll_keeps_recording_when_trigger_released_and_clears_lost_keys():
    s, clock = dt_state()
    tap(s, clock)
    clock.advance(0.1)
    s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers())
    assert s.active and s.trigger_held
    # Simulated lost key-up for trigger: poll clears held flag but never stops recording.
    assert s.poll_physical(trigger_down=False, escape_down=False) is None
    assert not s.trigger_held and s.active
    assert s.process(VK_RMENU, 0x38, EXT, True, KeyModifiers()).suppress is True  # being active swallows tap
    clock.advance(0.05)
    s.process(VK_RMENU, 0x38, EXT, False, KeyModifiers())
    assert s.active
    # Escape stops; poll clears Esc ownership if its key-up was lost.
    assert s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers()).action == Action.RELEASE
    assert s.esc_owned
    assert s.poll_physical(trigger_down=False, escape_down=True) is None
    assert s.esc_owned
    assert s.poll_physical(trigger_down=False, escape_down=False) is None
    assert not s.esc_owned
    assert s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers()) == HookDecision()


def test_finish_interaction_clears_recording_so_next_double_tap_works_without_escape():
    s, clock = dt_state()
    tap(s, clock)
    clock.advance(0.1)
    assert double_tap(s, clock, gap=0.0).action == Action.PRESS
    assert s.active
    s.finish_interaction()
    assert not s.active and not s.pending
    # Auto-stop/error path ends recording externally; Esc now passes normally.
    assert s.process(VK_ESCAPE, 0x01, 0, True, KeyModifiers()) == HookDecision()
    tap(s, clock)
    assert double_tap(s, clock).action == Action.PRESS


def test_update_shortcut_resets_double_tap_state():
    s, clock = dt_state()
    tap(s, clock)
    double_tap(s, clock, gap=0.05)
    assert s.active
    s.update_shortcut("f9")
    assert not s.active and not s.pending and s.shortcut.id == "f9"
    d1, u1 = tap(s, clock, vk=VK_F9, flags=0)
    assert d1.action is None and u1.action is None and s.pending
    assert double_tap(s, clock, vk=VK_F9, flags=0, gap=0.05).action == Action.PRESS


def test_factory_defaults_to_hold_and_optional_double_tap_mode():
    assert DEFAULT_ACTIVATION_MODE == ACTIVATION_HOLD
    assert ACTIVATION_MODES == (ACTIVATION_HOLD, ACTIVATION_DOUBLE_TAP_ESC)
    clock = FakeClock()
    default_state = create_hook_state("right_alt", clock=clock)
    assert isinstance(default_state, HookState)
    assert default_state.activation_mode == ACTIVATION_HOLD
    explicit_hold = create_hook_state("f8", "hold")
    assert isinstance(explicit_hold, HookState) and explicit_hold.shortcut.id == "f8"
    double_state = create_hook_state("right_alt", ACTIVATION_DOUBLE_TAP_ESC, clock=clock)
    assert isinstance(double_state, DoubleTapEscState)
    assert double_state.activation_mode == ACTIVATION_DOUBLE_TAP_ESC
    unknown = create_hook_state("right_alt", "not-a-mode", clock=clock)
    assert isinstance(unknown, HookState)


def test_activation_labels_and_instructions_are_persian_and_explicit():
    assert "Esc" in ACTIVATION_LABELS_FA[ACTIVATION_DOUBLE_TAP_ESC]
    assert "نگه" in ACTIVATION_LABELS_FA[ACTIVATION_HOLD]
    assert activation_mode_label_fa("double_tap_esc") == ACTIVATION_LABELS_FA[ACTIVATION_DOUBLE_TAP_ESC]
    double_text = trigger_instruction_fa("right_alt", ACTIVATION_DOUBLE_TAP_ESC)
    assert "دو بار" in double_text and "Esc" in double_text and "Alt راست" in double_text
    hold_text = trigger_instruction_fa("f8", ACTIVATION_HOLD)
    assert "نگه دارید" in hold_text and "F8" in hold_text and "Esc" not in hold_text


def test_hook_lifecycle_defaults_to_hold_and_switches_to_double_tap():
    if os.name != "nt":
        pytest.skip("Windows low-level keyboard hook")
    from aava.keyboard.hook import KeyboardHook

    hook = KeyboardHook("right_alt")
    assert isinstance(hook.state, HookState)  # hold Right Alt to talk is default again
    hook.start()
    try:
        assert hook.running
        assert hook.poll_physical() is False
        # Switching the optional interaction mode rebuilds the state machine.
        hook.update_shortcut("right_alt", ACTIVATION_DOUBLE_TAP_ESC)
        assert isinstance(hook.state, DoubleTapEscState)
        # Polling with no key down must never stop a double-tap recording.
        hook.state.active = True
        hook.poll_physical()
        assert hook.state.active is True
        # Back to hold mode; a physically "up" poll never force-releases hold PTT.
        hook.update_shortcut("f9", ACTIVATION_HOLD)
        assert isinstance(hook.state, HookState) and hook.state.shortcut.id == "f9"
        hook.interaction_finished()
    finally:
        hook.stop()
