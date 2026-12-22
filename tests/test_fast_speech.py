# -*- coding: utf-8 -*-
"""Optional real-model check for fast Persian speech (large-v3 vs turbo).

Enabled explicitly because the heavy model and fast fixture are optional and
this test is intentionally slow on CPU:
    AAVA_TEST_FAST_SPEECH=1 python -m pytest tests/test_fast_speech.py -q
Set AAVA_TEST_FAST_FORCE_CPU=1 to run without competing for a busy GPU.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from aava.audio.wav import read_wav
from aava.transcription.engine import WhisperEngine

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FAST_WAV = FIXTURES / "fast_fa_sample.wav"
MODELS_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AAVA" / "models"
LARGE_V3_DIR = Path(os.environ.get("AAVA_TEST_LARGE_V3_DIR", str(MODELS_DIR / "large-v3")))
TURBO_DIR = Path(os.environ.get("AAVA_TEST_TURBO_DIR", str(MODELS_DIR / "large-v3-turbo")))

EXPECTED_FAST = (
    "سلام، امروز رفتم بازار و چند تا میوه خریدم. راستش خیلی شلوغ بود و مجبور شدم توی صف "
    "طولانی بایستم. بعدش هم سریع برگشتم خونه تا کارهام رو انجام بدم."
)


def _enabled() -> bool:
    return os.environ.get("AAVA_TEST_FAST_SPEECH") == "1"


@pytest.mark.integration
@pytest.mark.skipif(not _enabled(), reason="set AAVA_TEST_FAST_SPEECH=1 to run fast-speech model comparison")
@pytest.mark.skipif(not (FAST_WAV.is_file() and (LARGE_V3_DIR / "model.bin").is_file()),
                    reason="fast fixture or large-v3 model not installed")
def test_large_v3_handles_fast_speech_and_beats_turbo_errors():
    audio, sr = read_wav(FAST_WAV)
    assert sr == 16000 and 8.5 < audio.size / sr < 10.5
    mode = "cpu" if os.environ.get("AAVA_TEST_FAST_FORCE_CPU") == "1" else "auto"
    large = WhisperEngine(LARGE_V3_DIR, "large-v3", mode)
    large.load()
    result = large.transcribe(audio, sr)
    text = result.text
    # Verified on large-v3 (CPU int8): these words were consistently wrong with turbo.
    assert "امروز رفتم بازار" in text
    assert "میوه" in text
    assert "برگشتم" in text
    assert "انجام بدم" in text
    assert result.empty_reason is None
    # Compared against turbo on the same fixture: turbo produced the fused/misheard
    # forms "میبه", "شلوق" and "کارهم"; large-v3 must not reproduce all of them.
    if (TURBO_DIR / "model.bin").is_file() and mode == "cpu":
        turbo = WhisperEngine(TURBO_DIR, "large-v3-turbo", "cpu")
        turbo.load()
        turbo_text = turbo.transcribe(audio, sr).text
        large_errors = sum(token in text for token in ("میبه", "شلوق", "کارهم", "صفحه"))
        turbo_errors = sum(token in turbo_text for token in ("میبه", "شلوق", "کارهم", "صفحه"))
        assert large_errors < turbo_errors
        assert "میوه" not in turbo_text or "میوه" in text
