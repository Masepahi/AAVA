# -*- coding: utf-8 -*-
"""Transcription unit tests (fake model), service tests and real-model integration."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from aava.audio.wav import TARGET_SAMPLE_RATE, read_wav
from aava.paths import AppPaths
from aava.transcription import engine as engine_module
from aava.transcription.engine import (
    CHUNK_MAX_SECONDS,
    WhisperEngine,
    TranscriptionError,
    TranscriptionResult,
    has_speech,
    split_audio_chunks,
)
from aava.transcription.models import MODEL_SPECS, ModelManager
from aava.transcription.service import WhisperService

SR = TARGET_SAMPLE_RATE


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def tone(seconds: float, sr: int = SR, amplitude: float = 0.15, freq: float = 220.0) -> np.ndarray:
    t = np.arange(int(round(seconds * sr)), dtype=np.float64) / sr
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def make_model_dir(root: Path, name: str = "small") -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text("{}", encoding="utf-8")
    (folder / "model.bin").write_bytes(b"fake model")
    (folder / "tokenizer.json").write_text("{}", encoding="utf-8")
    (folder / "vocabulary.json").write_text("{}", encoding="utf-8")
    return folder


class FakeInfo:
    language = "fa"


class FakeSegment:
    def __init__(self, text: str):
        self.text = text


def install_fake_whisper(monkeypatch, *, texts=None, fail_devices=(), fail_all=False):
    """Patch faster_whisper.WhisperModel and record calls."""
    import faster_whisper

    calls = {"init": [], "transcribe": []}
    scripted = texts if texts is not None else ["سلام دنیا"]
    if not isinstance(scripted, (list, tuple)):
        scripted = [scripted]

    class FakeWhisperModel:
        def __init__(self, model_size_or_path, device="auto", device_index=0, compute_type="default",
                     cpu_threads=0, num_workers=1, local_files_only=False, **kwargs):
            calls["init"].append({
                "path": str(model_size_or_path), "device": device, "compute_type": compute_type,
                "device_index": device_index, "cpu_threads": cpu_threads, "num_workers": num_workers,
                "local_files_only": local_files_only,
            })
            if fail_all or device in fail_devices:
                raise RuntimeError(f"simulated {device} load failure")
            self.device = device
            self.compute_type = compute_type

        def transcribe(self, audio, **kwargs):
            index = len(calls["transcribe"])
            calls["transcribe"].append({"audio_len": int(len(audio)), **kwargs})
            entry = scripted[min(index, len(scripted) - 1)]
            parts = entry if isinstance(entry, (list, tuple)) else [entry]
            return iter([FakeSegment(part) for part in parts]), FakeInfo()

    monkeypatch.setattr(faster_whisper, "WhisperModel", FakeWhisperModel)
    return calls


def wait_until(predicate, timeout: float = 5.0, message: str = "condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    pytest.fail(f"timed out waiting for {message}")


def run_transcription(service: WhisperService, audio: np.ndarray, timeout: float = 5.0):
    done = threading.Event()
    box: dict = {}

    def callback(ok, payload):
        box["ok"] = ok
        box["payload"] = payload
        done.set()

    service.transcribe_async(audio, callback)
    assert done.wait(timeout), "transcription callback timed out"
    return box["ok"], box["payload"]


class FakeModelManager:
    def __init__(self, installed=("small",), root: Path | None = None):
        self.installed = set(installed)
        self.root = root or Path("/fake/models")
        self.download_calls: list[str] = []

    def is_installed(self, model_id: str) -> bool:
        return model_id in self.installed

    def model_dir(self, model_id: str) -> Path:
        return self.root / model_id

    def size_bytes(self, model_id: str) -> int:
        return 0

    def installed_models(self):
        return sorted(self.installed)


# ---------------------------------------------------------------------------
# Model manager (no network)
# ---------------------------------------------------------------------------
def test_model_manager_downloads_once_and_cleans_cache(app_paths, monkeypatch):
    import huggingface_hub

    mgr = ModelManager(app_paths)
    calls = []

    def fake_snapshot_download(repo_id, local_dir=None, allow_patterns=None, **kwargs):
        calls.append({"repo_id": repo_id, "local_dir": local_dir, "allow_patterns": allow_patterns, "kwargs": kwargs})
        dest = Path(local_dir)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "config.json").write_text("{}", encoding="utf-8")
        (dest / "model.bin").write_bytes(b"x" * 1024)
        (dest / "tokenizer.json").write_text("{}", encoding="utf-8")
        (dest / "vocabulary.json").write_text("{}", encoding="utf-8")
        cache = dest / ".cache" / "huggingface"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "partial").write_bytes(b"junk")
        return str(dest)

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_snapshot_download)
    assert mgr.is_installed("small") is False
    progress = []
    path = mgr.download("small")
    assert path == app_paths.model_dir("small")
    assert mgr.is_installed("small") is True
    assert mgr.installed_models() == ["small"]
    assert (path / "model.bin").read_bytes() == b"x" * 1024
    assert not (path / ".cache").exists()
    assert len(calls) == 1
    assert calls[0]["repo_id"] == MODEL_SPECS["small"].repo_id
    assert "model.bin" in calls[0]["allow_patterns"]
    assert calls[0]["kwargs"] == {}  # no auth token / no extra arguments
    assert mgr.size_bytes("small") > 0
    # Second call is a no-op: the model is already installed.
    mgr.download("small")
    assert len(calls) == 1


def test_model_manager_rejects_incomplete_download_and_keeps_partial(app_paths, monkeypatch):
    import huggingface_hub

    def bad_snapshot(repo_id, local_dir=None, allow_patterns=None, **kwargs):
        dest = Path(local_dir)
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "config.json").write_text("{}", encoding="utf-8")
        return str(dest)

    monkeypatch.setattr(huggingface_hub, "snapshot_download", bad_snapshot)
    mgr = ModelManager(app_paths)
    with pytest.raises(RuntimeError, match="incomplete"):
        mgr.download("small")
    assert mgr.is_installed("small") is False
    assert (app_paths.model_dir("small") / "config.json").is_file()


def test_model_manager_propagates_network_failure_and_unknown_model(app_paths, monkeypatch):
    import huggingface_hub

    def blow_up(*args, **kwargs):
        raise ConnectionError("network down")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", blow_up)
    mgr = ModelManager(app_paths)
    with pytest.raises(ConnectionError):
        mgr.download("small")
    with pytest.raises(ValueError):
        mgr.download("not-a-model")
    assert mgr.size_bytes("small") >= 0


def test_model_files_requirement(app_paths):
    folder = app_paths.model_dir("small")
    folder.mkdir(parents=True, exist_ok=True)
    assert not ModelManager(app_paths).is_installed("small")
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (folder / name).write_text("x", encoding="utf-8")
    assert not ModelManager(app_paths).is_installed("small")  # vocabulary missing
    (folder / "vocabulary.txt").write_text("x", encoding="utf-8")
    assert ModelManager(app_paths).is_installed("small")


# ---------------------------------------------------------------------------
# Energy gate and chunking
# ---------------------------------------------------------------------------
def test_has_speech_distinguishes_silence_low_noise_and_speech():
    assert has_speech(np.zeros(SR, dtype=np.float32)) is False
    assert has_speech(np.zeros(0, dtype=np.float32)) is False
    rng = np.random.default_rng(1)
    very_quiet = (rng.standard_normal(SR) * 0.0003).astype(np.float32)
    assert has_speech(very_quiet) is False
    assert has_speech(tone(0.3, amplitude=0.05)) is True
    assert has_speech((rng.standard_normal(SR) * 0.05).astype(np.float32)) is True


def test_short_and_medium_recordings_are_yielded_untouched():
    audio = tone(2.0)
    chunks = list(split_audio_chunks(audio))
    assert len(chunks) == 1
    assert np.array_equal(chunks[0], audio)
    # 20 seconds with many natural pauses must still be a single chunk:
    # short pauses never finalize or split a recording.
    speech = np.concatenate([tone(2.0), np.zeros(int(0.6 * SR), dtype=np.float32)] * 7 + [tone(1.4)])
    assert speech.size / SR <= CHUNK_MAX_SECONDS
    assert len(list(split_audio_chunks(speech))) == 1


def test_long_recording_splits_at_natural_pauses_without_losing_samples():
    parts = []
    pause_positions = []
    cursor = 0
    pattern = [(18.0, "tone"), (1.5, "silence"), (18.0, "tone"), (1.5, "silence"),
               (18.0, "tone"), (1.5, "silence"), (9.0, "tone")]
    for seconds, kind in pattern:
        if kind == "tone":
            parts.append(tone(seconds))
        else:
            pause_positions.append((cursor, cursor + int(seconds * SR)))
            parts.append(np.zeros(int(seconds * SR), dtype=np.float32))
        cursor += len(parts[-1])
    audio = np.concatenate(parts)
    chunks = list(split_audio_chunks(audio))
    assert len(chunks) >= 3
    assert sum(len(c) for c in chunks) == len(audio)
    assert np.array_equal(np.concatenate(chunks), audio)
    assert all(0 < len(c) <= int(CHUNK_MAX_SECONDS * SR) for c in chunks)
    boundaries = np.cumsum([len(c) for c in chunks])[:-1]
    # Every split must land inside a silence pause, not inside speech.
    for boundary in boundaries:
        assert any(start <= boundary <= end for start, end in pause_positions), boundary
    # Splits are near the 20 s target rather than early/late.
    assert all(15.0 * SR <= b <= 25.0 * SR for b in boundaries[:1])


def test_long_continuous_speech_still_splits_losslessly_and_bounded():
    audio = tone(70.0, freq=330.0)
    chunks = list(split_audio_chunks(audio))
    assert len(chunks) >= 3
    assert np.array_equal(np.concatenate(chunks), audio)
    assert all(0 < len(c) <= int(CHUNK_MAX_SECONDS * SR) for c in chunks)
    assert all(len(c) >= 5 * SR for c in chunks)


def test_chunks_are_contiguous_views_of_original():
    audio = tone(58.0)
    chunks = list(split_audio_chunks(audio))
    assert len(chunks) >= 2
    rebuilt = np.empty(sum(len(c) for c in chunks), dtype=np.float32)
    pos = 0
    for chunk in chunks:
        rebuilt[pos:pos + len(chunk)] = chunk
        pos += len(chunk)
    assert np.array_equal(rebuilt, audio)
    assert np.shares_memory(chunks[0], audio)


# ---------------------------------------------------------------------------
# WhisperEngine with fake model
# ---------------------------------------------------------------------------
def test_engine_cpu_mode_loads_once_and_forces_persian_normalization(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path)
    calls = install_fake_whisper(monkeypatch, texts=["سلام، اين يك آزمايش است. مي شود كتاب را خواند؟"])
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 3)
    eng = WhisperEngine(folder, "small", "cpu")
    assert not eng.loaded
    assert eng.load() is eng
    assert eng.loaded and eng.device_used == "cpu" and eng.compute_type == "int8"
    assert eng.fallback_used is False
    assert len(calls["init"]) == 1
    init = calls["init"][0]
    assert init["device"] == "cpu" and init["compute_type"] == "int8"
    assert init["path"] == str(folder)
    assert init["local_files_only"] is True and init["num_workers"] == 1
    assert 1 <= init["cpu_threads"] <= 8

    eng.load()  # idempotent, no second model load
    assert len(calls["init"]) == 1

    result = eng.transcribe(tone(1.0))
    assert isinstance(result, TranscriptionResult)
    assert result.raw_text == "سلام، اين يك آزمايش است. مي شود كتاب را خواند؟"
    assert result.text == "سلام، این یک آزمایش است. می‌شود کتاب را خواند؟"
    assert result.language == "fa"
    assert result.model == "small" and result.device == "cpu" and result.compute_type == "int8"
    assert result.duration == pytest.approx(1.0)
    assert result.processing_seconds >= 0.0
    assert result.chunks == 1 and result.segments == 1
    assert result.empty_reason is None
    assert len(calls["transcribe"]) == 1
    kwargs = calls["transcribe"][0]
    assert kwargs["language"] == "fa"
    assert kwargs["task"] == "transcribe"
    assert kwargs["beam_size"] == 5
    assert kwargs["vad_filter"] is False
    assert kwargs["condition_on_previous_text"] is False
    assert kwargs["temperature"] == 0.0
    assert kwargs.get("initial_prompt") is None  # no prompt leakage / dropped repeats
    assert calls["transcribe"][0]["audio_len"] == SR


def test_engine_auto_uses_cuda_when_available(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path)
    calls = install_fake_whisper(monkeypatch, texts=["سلام"])
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 1)
    eng = WhisperEngine(folder, "large-v3-turbo", "auto")
    eng.load()
    assert eng.device_used == "cuda" and eng.compute_type == "float16"
    assert eng.fallback_used is False and eng.fallback_reason is None
    assert [c["device"] for c in calls["init"]] == ["cuda"]
    assert calls["init"][0]["compute_type"] == "float16"


def test_engine_large_v3_uses_int8_float16_on_cuda_for_8gb_gpus(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path, "large-v3")
    calls = install_fake_whisper(monkeypatch, texts=["سلام"], fail_devices=("cuda",))
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 1)
    eng = WhisperEngine(folder, "large-v3", "auto")
    assert eng.cuda_compute_type == "int8_float16"
    eng.load()
    assert eng.device_used == "cpu" and eng.compute_type == "int8"
    assert eng.fallback_used is True and eng.fallback_reason == "cuda_load_failed"
    assert [(c["device"], c["compute_type"]) for c in calls["init"]] == [
        ("cuda", "int8_float16"), ("cuda", "float16"), ("cpu", "int8"),
    ]


def test_engine_large_v3_uses_float16_cuda_when_quantized_load_fails(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path, "large-v3")
    calls = install_fake_whisper(monkeypatch, texts=["سلام"])
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 1)

    # Simulate only the first (int8_float16) CUDA attempt failing: patch the
    # fake model to accept float16 after rejecting int8_float16.
    import faster_whisper

    original = faster_whisper.WhisperModel

    class Float16OK(original):
        def __init__(self, *args, **kwargs):
            if kwargs.get("compute_type") == "int8_float16":
                calls["init"].append({"device": kwargs.get("device"), "compute_type": kwargs.get("compute_type")})
                raise RuntimeError("simulated int8_float16 failure")
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(faster_whisper, "WhisperModel", Float16OK)
    eng = WhisperEngine(folder, "large-v3", "auto")
    eng.load()
    assert eng.device_used == "cuda" and eng.compute_type == "float16"
    assert eng.fallback_used is False
    assert [(c["device"], c["compute_type"]) for c in calls["init"]] == [
        ("cuda", "int8_float16"), ("cuda", "float16"),
    ]
    assert eng.transcribe(tone(0.5)).text == "سلام"


def test_engine_turbo_keeps_float16_on_cuda(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path, "large-v3-turbo")
    calls = install_fake_whisper(monkeypatch, texts=["سلام"])
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 1)
    eng = WhisperEngine(folder, "large-v3-turbo", "auto")
    assert eng.cuda_compute_type == "float16"
    eng.load()
    assert eng.device_used == "cuda" and eng.compute_type == "float16"
    assert calls["init"][0]["compute_type"] == "float16"


def test_engine_auto_falls_back_to_cpu_when_cuda_load_fails(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path)
    calls = install_fake_whisper(monkeypatch, texts=["سلام"], fail_devices=("cuda",))
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 1)
    eng = WhisperEngine(folder, "large-v3-turbo", "auto")
    eng.load()
    assert eng.device_used == "cpu" and eng.compute_type == "int8"
    assert eng.fallback_used is True
    assert eng.fallback_reason == "cuda_load_failed"
    assert [(c["device"], c["compute_type"]) for c in calls["init"]] == [("cuda", "float16"), ("cpu", "int8")]
    result = eng.transcribe(tone(0.5))
    assert result.text == "سلام" and result.device == "cpu"


def test_engine_explicit_cuda_falls_back_and_reports_reason(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path)
    calls = install_fake_whisper(monkeypatch, texts=["سلام"], fail_devices=("cuda",))
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 1)
    eng = WhisperEngine(folder, "large-v3-turbo", "cuda")
    eng.load()
    assert eng.device_used == "cpu" and eng.fallback_used is True
    assert eng.fallback_reason == "cuda_load_failed"


def test_engine_cuda_unavailable_falls_back_to_cpu(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path)
    calls = install_fake_whisper(monkeypatch, texts=["سلام"])
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 0)
    explicit = WhisperEngine(folder, "large-v3-turbo", "cuda")
    explicit.load()
    assert explicit.device_used == "cpu" and explicit.fallback_used is True
    assert explicit.fallback_reason == "cuda_unavailable"
    assert [c["device"] for c in calls["init"]] == ["cpu"]

    calls["init"].clear()
    auto = WhisperEngine(folder, "large-v3-turbo", "auto")
    auto.load()
    assert auto.device_used == "cpu" and auto.fallback_used is False
    assert auto.fallback_reason is None
    assert [c["device"] for c in calls["init"]] == ["cpu"]


def test_engine_raises_when_cpu_also_fails(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path)
    calls = install_fake_whisper(monkeypatch, texts=["سلام"], fail_all=True)
    monkeypatch.setattr(WhisperEngine, "_cuda_count", lambda self: 1)
    eng = WhisperEngine(folder, "large-v3-turbo", "auto")
    with pytest.raises(TranscriptionError) as info:
        eng.load()
    assert info.value.code == "engine_load"
    assert "CPU" in info.value.message_fa
    assert [(c["device"], c["compute_type"]) for c in calls["init"]] == [("cuda", "float16"), ("cpu", "int8")]
    assert not eng.loaded


def test_engine_missing_model_raises_before_loading_whisper(monkeypatch, tmp_path):
    calls = install_fake_whisper(monkeypatch)
    missing = tmp_path / "does-not-exist"
    with pytest.raises(TranscriptionError) as info:
        WhisperEngine(missing, "small", "cpu").load()
    assert info.value.code == "model_missing"
    assert calls["init"] == []
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(TranscriptionError) as info2:
        WhisperEngine(empty, "small", "cpu").load()
    assert info2.value.code == "model_missing"


def test_engine_transcribe_before_load_raises(monkeypatch, tmp_path):
    install_fake_whisper(monkeypatch)
    with pytest.raises(TranscriptionError) as info:
        WhisperEngine(make_model_dir(tmp_path), "small", "cpu").transcribe(tone(1.0))
    assert info.value.code == "engine_load"


def test_engine_silence_and_short_audio_never_call_model(monkeypatch, tmp_path):
    calls = install_fake_whisper(monkeypatch, texts=["hallucination"])
    eng = WhisperEngine(make_model_dir(tmp_path), "small", "cpu")
    eng.load()
    silent = eng.transcribe(np.zeros(SR * 2, dtype=np.float32))
    assert silent.text == "" and silent.empty_reason == "silence" and silent.chunks == 0
    tiny = eng.transcribe(tone(0.1))
    assert tiny.text == "" and tiny.empty_reason == "too_short"
    quiet = eng.transcribe(tone(2.0, amplitude=0.0005))
    assert quiet.text == "" and quiet.empty_reason == "silence"
    assert calls["transcribe"] == []


def test_engine_empty_or_punctuation_only_model_output_is_reported(monkeypatch, tmp_path):
    install_fake_whisper(monkeypatch, texts=["   ", "؟"])
    eng = WhisperEngine(make_model_dir(tmp_path), "small", "cpu")
    eng.load()
    empty = eng.transcribe(tone(1.0))
    assert empty.text == "" and empty.empty_reason == "empty"
    punct = eng.transcribe(tone(1.0))
    assert punct.text == "" and punct.empty_reason == "no_speech"


def test_engine_joins_multiple_segments_and_chunks(monkeypatch, tmp_path):
    parts = [tone(18.0), np.zeros(int(1.5 * SR), dtype=np.float32), tone(18.0),
             np.zeros(int(1.5 * SR), dtype=np.float32), tone(15.0)]
    audio = np.concatenate(parts)
    calls = install_fake_whisper(monkeypatch, texts=[["قسمت اول", "ادامه اول"], "قسمت دوم", "قسمت سوم"])
    eng = WhisperEngine(make_model_dir(tmp_path), "small", "cpu")
    eng.load()
    result = eng.transcribe(audio)
    assert result.chunks == len(calls["transcribe"]) >= 3
    assert sum(c["audio_len"] for c in calls["transcribe"]) == len(audio)
    assert all(c["audio_len"] <= int(CHUNK_MAX_SECONDS * SR) for c in calls["transcribe"])
    assert result.text == "قسمت اول ادامه اول قسمت دوم قسمت سوم"
    assert result.raw_text == "قسمت اول ادامه اول قسمت دوم قسمت سوم"
    assert result.segments == 4
    assert all(c["language"] == "fa" and c["task"] == "transcribe" for c in calls["transcribe"])


def test_engine_resamples_non_16k_input(monkeypatch, tmp_path):
    calls = install_fake_whisper(monkeypatch, texts=["سلام"])
    eng = WhisperEngine(make_model_dir(tmp_path), "small", "cpu")
    eng.load()
    result = eng.transcribe(tone(1.0, sr=48000), sample_rate=48000)
    assert result.duration == pytest.approx(1.0, abs=0.01)
    assert calls["transcribe"][0]["audio_len"] == pytest.approx(16000, abs=2)


def test_engine_passes_configured_hotwords_and_omits_blank(monkeypatch, tmp_path):
    folder = make_model_dir(tmp_path)
    calls = install_fake_whisper(monkeypatch, texts=["سلام"])
    eng = WhisperEngine(folder, "large-v3", "cpu", hotwords="  قهوه   کافه، چای ")
    eng.load()
    result = eng.transcribe(tone(0.5))
    assert result.text == "سلام"
    assert calls["transcribe"][0]["hotwords"] == "قهوه کافه، چای"

    calls["transcribe"].clear()
    eng.hotwords = "   "
    eng.transcribe(tone(0.5))
    assert "hotwords" not in calls["transcribe"][0]


def test_engine_unload_releases_model():
    # Basic state check without a model load; real unload is exercised in integration tests.
    eng = WhisperEngine(Path("/nonexistent"), "small", "cpu")
    assert not eng.loaded
    eng.unload()
    assert not eng.loaded


# ---------------------------------------------------------------------------
# WhisperService worker/queue behaviour
# ---------------------------------------------------------------------------
class FakeEngine:
    def __init__(self, path, model_id, mode, factory):
        self.path = path
        self.model_id = model_id
        self.mode = mode
        self.factory = factory
        self.loaded = False
        self.device_used = None
        self.compute_type = None
        self.fallback_used = False
        self.fallback_reason = None
        self.transcribe_calls = 0
        self.unloaded = False

    def load(self):
        self.factory.load_calls.append((self.model_id, self.mode))
        self.factory.load_paths.append(str(self.path))
        if self.mode in self.factory.fail_modes:
            raise TranscriptionError("بارگذاری ناموفق تست", "simulated", code="engine_load")
        self.loaded = True
        self.fallback_used = self.mode == "cuda" and self.factory.force_fallback
        self.fallback_reason = "cuda_load_failed" if self.fallback_used else None
        self.device_used = "cpu" if (self.mode == "cpu" or self.fallback_used) else ("cuda" if self.mode in ("auto", "cuda") else "cpu")
        self.compute_type = "int8" if self.device_used == "cpu" else "float16"
        self.factory.instances.append(self)

    def transcribe(self, audio, sample_rate=SR):
        self.transcribe_calls += 1
        self.factory.transcribe_calls.append((self.model_id, self.mode))
        if self.factory.transcribe_error is not None:
            raise self.factory.transcribe_error
        return TranscriptionResult(
            text=self.factory.result_text,
            raw_text=self.factory.result_text,
            duration=len(audio) / SR,
            device=self.device_used,
            compute_type=self.compute_type,
            model=self.model_id,
            requested_mode=self.mode,
            chunks=1,
        )

    def unload(self):
        self.loaded = False
        self.unloaded = True
        self.factory.unload_calls += 1


class EngineFactory:
    def __init__(self, fail_modes=(), force_fallback=False, result_text="سلام دنیا", transcribe_error=None):
        self.fail_modes = set(fail_modes)
        self.force_fallback = force_fallback
        self.result_text = result_text
        self.transcribe_error = transcribe_error
        self.load_calls: list[tuple[str, str]] = []
        self.load_paths: list[str] = []
        self.transcribe_calls: list[tuple[str, str]] = []
        self.unload_calls = 0
        self.instances: list[FakeEngine] = []

    def __call__(self, path, model_id, mode):
        return FakeEngine(path, model_id, mode, self)


def test_service_loads_model_once_and_reuses_it(monkeypatch):
    models = FakeModelManager(("small",))
    factory = EngineFactory()
    events = []
    service = WhisperService(models, "auto", "small", on_event=events.append, engine_factory=factory)
    try:
        ok1, res1 = run_transcription(service, tone(1.0))
        ok2, res2 = run_transcription(service, tone(0.5))
        assert ok1 and ok2
        assert res1.text == "سلام دنیا" and res2.text == "سلام دنیا"
        assert factory.load_calls == [("small", "auto")]
        assert len(factory.instances) == 1
        assert factory.instances[0].transcribe_calls == 2
        assert [e["type"] for e in events] == ["engine_loading", "engine_ready"]
        assert events[1]["device"] == "cuda" and events[1]["fallback"] is False
        assert str(factory.load_paths[0]) == str(models.model_dir("small"))
    finally:
        service.shutdown()


def test_service_preload_then_transcribe_does_not_reload(monkeypatch):
    models = FakeModelManager(("small",))
    factory = EngineFactory()
    events = []
    service = WhisperService(models, "cpu", "small", on_event=events.append, engine_factory=factory)
    try:
        service.preload_async()
        wait_until(lambda: any(e["type"] == "engine_ready" for e in events), message="preload ready")
        ok, result = run_transcription(service, tone(0.5))
        assert ok and result.text
        assert factory.load_calls == [("small", "cpu")]
        assert factory.transcribe_calls == [("small", "cpu")]
    finally:
        service.shutdown()


def test_service_reconfigure_reloads_engine_and_emits_fallback_event():
    models = FakeModelManager(("small", "large-v3-turbo"))
    factory = EngineFactory(force_fallback=True)
    events = []
    service = WhisperService(models, "auto", "small", on_event=events.append, engine_factory=factory)
    try:
        ok, _ = run_transcription(service, tone(0.5))
        assert ok
        service.configure("cuda", "large-v3-turbo")
        ok, result = run_transcription(service, tone(0.5))
        assert ok
        assert factory.load_calls == [("small", "auto"), ("large-v3-turbo", "cuda")]
        assert factory.instances[0].unloaded is True
        assert result.model == "large-v3-turbo"
        ready_events = [e for e in events if e["type"] == "engine_ready"]
        assert ready_events[-1]["fallback"] is True
        assert ready_events[-1]["fallback_reason"] == "cuda_load_failed"
        assert ready_events[-1]["model"] == "large-v3-turbo"
        ready_events2 = [e for e in events if e["type"] == "engine_loading"]
        assert len(ready_events2) == 2
    finally:
        service.shutdown()


def test_service_hotwords_update_is_applied_without_reloading_engine():
    models = FakeModelManager(("small",))
    factory = EngineFactory()
    events = []
    service = WhisperService(
        models, "cpu", "small", on_event=events.append, engine_factory=factory, hotwords="قهوه"
    )
    try:
        ok, _ = run_transcription(service, tone(0.5))
        assert ok
        instance = factory.instances[0]
        assert instance.hotwords == "قهوه"
        service.configure("cpu", "small", "قهوه، کافه")
        ok, _ = run_transcription(service, tone(0.5))
        assert ok
        assert factory.load_calls == [("small", "cpu")]  # no model reload
        assert instance.transcribe_calls == 2
        assert instance.hotwords == "قهوه، کافه"
        service.configure("cpu", "small", "")
        ok, _ = run_transcription(service, tone(0.5))
        assert ok and instance.hotwords == ""
    finally:
        service.shutdown()


def test_service_missing_model_reports_error_without_loading_engine():
    models = FakeModelManager(())
    factory = EngineFactory()
    events = []
    service = WhisperService(models, "auto", "small", on_event=events.append, engine_factory=factory)
    try:
        ok, err = run_transcription(service, tone(0.5))
        assert ok is False
        assert isinstance(err, TranscriptionError) and err.code == "model_missing"
        assert factory.load_calls == []
        assert [e["type"] for e in events] == ["engine_failed"]
        assert events[0]["code"] == "model_missing"
        assert "مدل" in events[0]["message"]
    finally:
        service.shutdown()


def test_service_engine_load_failure_is_propagated_to_callback():
    models = FakeModelManager(("small",))
    factory = EngineFactory(fail_modes=("cpu",))
    events = []
    service = WhisperService(models, "cpu", "small", on_event=events.append, engine_factory=factory)
    try:
        ok, err = run_transcription(service, tone(0.5))
        assert ok is False and isinstance(err, TranscriptionError) and err.code == "engine_load"
        assert events[-1]["type"] == "engine_failed" and events[-1]["code"] == "engine_load"
    finally:
        service.shutdown()


def test_service_transcription_error_keeps_engine_and_reports_to_callback():
    models = FakeModelManager(("small",))
    factory = EngineFactory(transcribe_error=TranscriptionError("خطای تست", "boom", code="transcription_failed"))
    events = []
    service = WhisperService(models, "cpu", "small", on_event=events.append, engine_factory=factory)
    try:
        ok, err = run_transcription(service, tone(0.5))
        assert ok is False and err.code == "transcription_failed"
        factory.transcribe_error = None
        ok2, result = run_transcription(service, tone(0.5))
        assert ok2 and result.text == "سلام دنیا"
        assert factory.load_calls == [("small", "cpu")]  # engine was not reloaded
        assert len(factory.instances) == 1
    finally:
        service.shutdown()


def test_service_shutdown_rejects_new_jobs_and_ignores_pending():
    models = FakeModelManager(("small",))
    factory = EngineFactory()
    service = WhisperService(models, "cpu", "small", engine_factory=factory)
    service.shutdown()
    with pytest.raises(RuntimeError):
        service.transcribe_async(tone(0.5), lambda ok, payload: None)
    service.shutdown()  # idempotent


# ---------------------------------------------------------------------------
# Real-model integration tests (skipped automatically if model not installed)
# ---------------------------------------------------------------------------
REAL_MODEL_ID = "large-v3-turbo"
_base_data_dir = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or ".")
_real_model_dir = (
    Path(os.environ["AAVA_TEST_MODEL_DIR"])
    if os.environ.get("AAVA_TEST_MODEL_DIR")
    else _base_data_dir / "AAVA" / "models" / REAL_MODEL_ID
)
HAS_REAL_MODEL = (_real_model_dir / "model.bin").is_file()
requires_real_model = pytest.mark.skipif(not HAS_REAL_MODEL, reason=f"model not installed at {_real_model_dir}")

EXPECTED_PERSIAN = "سلام، این یک آزمایش برای تبدیل گفتار فارسی به متن است. امروز هوا خیلی خوب است و من می‌خواهم به بازار بروم."


def assert_real_persian_transcript(text: str):
    assert "آزمایش" in text
    assert "تبدیل گفتار فارسی به متن" in text
    assert "هوا خیلی خوب" in text
    assert "بازار" in text
    assert "ی" in text and "ک" in text
    # Arabic variants must have been normalized away.
    for forbidden in ("\u064a", "\u0643", "\u0629"):
        assert forbidden not in text
    # ZWNJ in می‌خواهم and Persian punctuation are preserved.
    assert "می\u200cخواهم" in text
    assert "،" in text
    assert text.rstrip().endswith(".") or text.rstrip().endswith("؟") or text.rstrip().endswith("!")


@pytest.mark.integration
@requires_real_model
def test_real_model_transcribes_persian_fixture(persian_fixture_wav):
    audio, sr = read_wav(persian_fixture_wav)
    assert sr == 16000 and audio.size > 6 * 16000
    eng = WhisperEngine(_real_model_dir, REAL_MODEL_ID, "auto")
    eng.load()
    assert eng.loaded
    assert eng.device_used in ("cuda", "cpu")
    result = eng.transcribe(audio, sr)
    assert result.language == "fa"
    assert result.empty_reason is None
    assert result.device == eng.device_used
    assert result.model == REAL_MODEL_ID
    assert result.chunks == 1
    assert result.processing_seconds < 30.0
    assert_real_persian_transcript(result.text)
    # The known clean fixture should be transcribed nearly verbatim.
    assert result.text == EXPECTED_PERSIAN or result.text.strip(" .") == EXPECTED_PERSIAN.strip(" .")


@pytest.mark.integration
@requires_real_model
def test_real_model_cpu_fallback_transcribes_persian(persian_fixture_wav):
    audio, sr = read_wav(persian_fixture_wav)
    eng = WhisperEngine(_real_model_dir, REAL_MODEL_ID, "cpu")
    eng.load()
    assert eng.device_used == "cpu"
    assert eng.compute_type == "int8"
    assert eng.fallback_used is False
    result = eng.transcribe(audio, sr)
    assert result.device == "cpu"
    assert_real_persian_transcript(result.text)
    # Silence must stay silent even with the real model loaded.
    silent = eng.transcribe(np.zeros(SR * 2, dtype=np.float32))
    assert silent.text == "" and silent.empty_reason == "silence"


@pytest.mark.integration
@requires_real_model
def test_real_model_transcribes_long_recording_with_pauses(persian_fixture_wav):
    audio, _ = read_wav(persian_fixture_wav)
    pause = np.zeros(int(1.5 * SR), dtype=np.float32)
    long_audio = np.concatenate([audio, pause, audio, pause, audio])
    assert long_audio.size / SR > 28
    eng = WhisperEngine(_real_model_dir, REAL_MODEL_ID, "auto")
    eng.load()
    result = eng.transcribe(long_audio, SR)
    assert result.chunks >= 2
    assert result.empty_reason is None
    assert result.text.count("بازار") >= 3
    assert "آزمایش" in result.text
    # No samples were dropped, so all three repetitions are present.
    assert result.text.count("تبدیل گفتار فارسی به متن") >= 3
