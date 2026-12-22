"""Global shortcuts and push-to-talk state machines."""
from .shortcuts import (
    ACTIVATION_DOUBLE_TAP_ESC,
    ACTIVATION_HOLD,
    ACTIVATION_MODES,
    DEFAULT_ACTIVATION_MODE,
    DoubleTapEscState,
    HookDecision,
    HookState,
    KeyModifiers,
    SHORTCUTS,
    ShortcutSpec,
    activation_mode_label_fa,
    create_hook_state,
    get_shortcut,
    normalize_activation_mode,
    shortcut_label_fa,
    trigger_instruction_fa,
)

__all__ = [
    "ACTIVATION_DOUBLE_TAP_ESC", "ACTIVATION_HOLD", "ACTIVATION_MODES",
    "DEFAULT_ACTIVATION_MODE", "DoubleTapEscState", "HookDecision", "HookState",
    "KeyModifiers", "SHORTCUTS", "ShortcutSpec", "activation_mode_label_fa",
    "create_hook_state", "get_shortcut", "normalize_activation_mode",
    "shortcut_label_fa", "trigger_instruction_fa",
]
