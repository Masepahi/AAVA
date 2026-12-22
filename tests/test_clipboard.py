# -*- coding: utf-8 -*-
"""Real Windows clipboard Unicode tests (contents restored afterwards)."""
from __future__ import annotations

import os

import pytest

from aava.clipboard import get_clipboard_text, set_clipboard_text

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Win32 clipboard is Windows-only")

SAMPLES = [
    "سلام، دنیا!",
    "می‌شود و نمی‌شود؛ کتاب‌ها ۱۲۳۴ و 2026.",
    "خط اول\nخط دوم\tبا تب",
    "Emoji: 😀🚀 and ZWNJ: \u200c",
    "",
    "x" * 50000,
]


def test_clipboard_unicode_roundtrip():
    previous = get_clipboard_text()
    try:
        for sample in SAMPLES:
            assert set_clipboard_text(sample) is True
            got = get_clipboard_text()
            assert got == sample
            if sample:
                assert len(got) == len(sample)
    finally:
        # Never leave test text on the user's clipboard.
        set_clipboard_text(previous)


def test_clipboard_persian_codepoints_are_exact():
    previous = get_clipboard_text()
    text = "پ چ ژ گ ک ی ۀ ئ ء آ ا ۰۱۲۳۴۵۶۷۸۹ ٫ ٬ ، ؛ ؟"
    try:
        assert set_clipboard_text(text)
        raw = get_clipboard_text()
        assert raw == text
        assert [ord(c) for c in raw] == [ord(c) for c in text]
        assert "\u200c" not in raw  # no accidental ZWNJ injection for normal spaces
    finally:
        set_clipboard_text(previous)


def test_clipboard_non_string_rejected():
    with pytest.raises(TypeError):
        set_clipboard_text(123)  # type: ignore[arg-type]
