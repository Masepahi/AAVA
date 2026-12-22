# -*- coding: utf-8 -*-
"""Live microphone check: open the default input device, record briefly, report levels.

Usage: python scripts/live_mic_check.py [seconds]
Requires a real Windows audio input device and an interactive desktop session.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aava.audio.devices import default_input_device, list_input_devices  # noqa: E402
from aava.audio.recorder import AudioRecorder  # noqa: E402


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
    devices = list_input_devices()
    print(f"input devices: {len(devices)}")
    for dev in devices[:6]:
        print(f"  [{dev.index}] {dev.display_name} sr={dev.default_samplerate:.0f} default={dev.is_default}")
    selected = default_input_device(devices)
    if selected is None:
        print("FAIL: no input device found")
        return 1
    print(f"selected default: {selected.display_name}")
    recorder = AudioRecorder()
    try:
        recorder.start(None)
        time.sleep(seconds)
        result = recorder.stop()
    except Exception as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}")
        return 1
    if result is None:
        print("FAIL: recorder returned no result")
        return 1
    print(
        f"recorded duration={result.duration:.2f}s frames={result.audio.size} input_sr={result.raw_sample_rate} "
        f"output_sr={result.sample_rate} chunks={result.chunks} peak={result.peak:.3f} rms={result.rms:.4f}"
    )
    if result.duration < seconds * 0.8 or result.audio.size == 0:
        print("FAIL: captured duration too short")
        return 1
    print("PASS: microphone opened, audio frames captured, stream released")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
