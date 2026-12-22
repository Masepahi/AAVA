# AAVA Architecture

## Overview

AAVA is a Python 3.11 / PySide6 Windows desktop application. Its single purpose is
hold-to-talk Persian dictation: record microphone audio while a global shortcut
is held, transcribe locally with Faster-Whisper (CTranslate2), then inject the
final Persian text into the previously focused application and copy the exact
same text to the clipboard.

```
Hotkey thread            GUI thread (Qt)                    Whisper worker thread
-------------            ---------------                    ---------------------
WH_KEYBOARD_LL  --Qt-->  AppController  --SerialWorker-->  WhisperService
  HookState (pure)         |    ^                             |  _ensure_engine (cache)
  press/release/cancel     |    |                             |  WhisperEngine.transcribe
  AltGr replay             v    |                             v
                        AudioRecorder                  TranscriptionResult
                        (PortAudio InputStream)              |
                           |  WAV temp                          |
                           +-----------> job callback <-------+
                                              |
                                              +--> inject_text (clipboard + SendInput)
                                                   in the worker thread
```

PySide signals are emitted from worker threads and queued to the GUI thread;
only the controller mutates UI-facing state.

## Modules

| Module | Responsibility |
|---|---|
| `app.py` | Entry point: console flags, QApplication, single-instance guard, wiring, fatal error dialog |
| `aava/controller.py` | `AppController`: state machine for PTT, watchdog, mic test, retry, settings apply, model download, UI state snapshot |
| `aava/settings/store.py` | Validated dataclass `Settings`, atomic JSON store (`utf-8-sig` tolerant), hardware-aware defaults |
| `aava/settings/startup.py` | HKCU Run registration, quoting of executable paths |
| `aava/keyboard/shortcuts.py` | Shortcut catalogue and pure `HookState` state machine (press, repeat, release, cancel, AltGr replay decision) |
| `aava/keyboard/hook.py` | `WH_KEYBOARD_LL` hook on a dedicated message-loop thread; ignores injected events; physical watchdog |
| `aava/audio/devices.py` | Input-only enumeration, WASAPI-preferred default, stable key `hostApi|name`, Persian error mapping, privacy settings launcher |
| `aava/audio/recorder.py` | `sounddevice.InputStream` lifecycle, callback buffering, sample-rate fallback, resampling to 16 kHz, device-loss/auto-stop flags, stale-callback protection |
| `aava/audio/wav.py` | PCM16 WAV I/O, soxr resampling with linear fallback |
| `aava/clipboard/winclip.py` | Direct Win32 `CF_UNICODETEXT` get/set with retry loop; usable off the GUI thread |
| `aava/text_injection/sendinput.py` | Win32 `INPUT`/`KEYBDINPUT` structures, `KEYEVENTF_UNICODE` pairs, surrogate/newline handling, AltGr trigger replay |
| `aava/text_injection/injector.py` | Injection policy: clipboard first, focus/elevation/own-window checks, fallback statuses and Persian messages |
| `aava/text_injection/win32.py` | Foreground HWND/PID and token-elevation queries |
| `aava/transcription/normalize.py` | Persian normalisation: Arabic yeh/kaf/teh-marbuta, digits, ZWNJ lexicon and plural suffix, punctuation, whitespace |
| `aava/transcription/models.py` | Model catalogue, approximate sizes, `ModelManager` (download + completeness check + cache cleanup) |
| `aava/transcription/hardware.py` | Discovers pip-bundled NVIDIA DLLs, prepends to PATH / `os.add_dll_directory`, probes CUDA via CTranslate2 |
| `aava/transcription/engine.py` | `WhisperEngine`: CUDA→CPU attempts, energy speech gate, pause-aware chunk splitter, forced Persian transcription, normalization |
| `aava/transcription/service.py` | `SerialWorker` + `WhisperService`: one permanent model instance, background load, queued jobs, engine events |
| `aava/ui/` | Dark RTL theme, Vazirmatn fonts, programmatic/asset icons, main window, overlay indicator, settings dialog, first-run dialog, tray wiring |
| `aava/single_instance.py` | QLocalServer/QLocalSocket named-pipe guard with polling drain for reliable cross-process delivery |
| `installer/` | PyInstaller spec, Inno Setup script, version resource, build script |

## Push-to-talk flow

1. Low-level hook callback receives `Right Alt` down. `HookState` ignores injected
   flags, checks modifiers, starts ownership, suppresses the key event, and emits
   `on_press` (queued to the GUI thread).
2. Controller verifies the selected model is installed, calls `AudioRecorder.start()`,
   captures the foreground HWND only later at release, shows the non-activating overlay.
3. While held: auto-repeat key-downs are swallowed; any other key cancels PTT
   (with RightAlt+letter non-modifier combinations replayed as AltGr so layout
   characters still work); releasing the trigger emits `on_release`.
4. On release: stream is stopped and closed outside the audio callback; mono float
   audio is resampled to 16 kHz; a temp WAV is written; a job is submitted.
5. Worker: ensures the model (loading once and caching), gates silence, splits long
   recordings at low-energy pauses without dropping samples, transcribes each chunk
   with `language="fa", task="transcribe", beam_size=5, temperature=0.0`, joins and
   normalizes text.
6. Worker finalization (still off the GUI thread): on failure moves temp WAV to
   `pending/`; on empty text deletes temp WAV; on success calls `inject_text()` which
   copies to clipboard and sends Unicode input to the foreground HWND captured at
   release, then deletes the audio. Results are queued to the controller for UI/tray.

## Why these transcription settings?

The engine was tuned against a real Persian speech fixture on the target RTX 4060:

- `language="fa"` + `task="transcribe"` prevents translation/transliteration.
- No `initial_prompt`: a prompt caused repeated audio to be dropped in testing.
- `temperature=0.0` with beam search is deterministic and avoided slower fallback
  sampling that sometimes collapsed repeated sentences. Energy gating handles
  silence, so fallback sampling is not needed for silence rejection.
- `condition_on_previous_text=False` keeps chunks independent (no runaway loops).
- `without_timestamps=True` is used because chunks are already bounded and text-only
  output is required. Pause-aware splitting preserves every sample and splits long
  audio near 20 s at measured low-energy regions.
- CPU fallback uses `int8`; CUDA uses `float16`; model weights are never reloaded for
  each recording.

## Threading and lifetime

- Hook thread: daemon, message loop, minimal callback; watchdog `poll_physical()` is
  called every 50 ms from the GUI thread to recover a missing key-up.
- Audio: PortAudio owns its callback thread. Callbacks only append copies under an
  RLock and update atomic flags. `stop()` closes the stream outside that lock and
  invalidates the callback token so late callbacks are discarded.
- Whisper worker: one daemon thread with a FIFO queue; all CTranslate2 calls are
  serialized. A configuration change causes the next job to unload and reload.
- Download thread: daemon, separate from the model worker; a QTimer polls directory
  size for progress. Downloads are resumable because partial files are retained.
- Shutdown stops timers, stops the hook, releases the recorder, closes the service
  queue and clears `tmp/`; `pending/` survives for retry.

## Privacy and security choices

- No telemetry, accounts or background HTTP calls; Hugging Face telemetry and
  implicit tokens are disabled through environment variables.
- Logs contain technical metadata only (never audio or transcript text).
- Temp audio is deleted after every successfully transcribed utterance, including
  clipboard-only fallbacks; failed audio is retained only for explicit retry and
  expires after seven days.
- Own-window and changed-focus targets never receive synthetic typing to avoid
  pasting into the wrong place. Elevated targets are detected via token elevation
  before calling `SendInput`, because UIPI would otherwise block input silently.
- Injected keyboard events from our own replay or automation are ignored by the
  hook (`LLKHF_INJECTED`), preventing feedback loops.

## Packaging

PyInstaller builds an onedir distribution (`AAVA.exe` + `_internal/`) with Python,
PySide6 Essentials, Faster-Whisper/CTranslate2, ONNX Runtime (VAD), PyAV, portaudio,
Vazirmatn fonts, and NVIDIA CUDA 12/cuDNN 9 DLLs under `_internal/nvidia/`. The
speech model is intentionally excluded. Inno Setup wraps the directory into
`AAVA-Setup-1.0.0.exe` with Start Menu/optional desktop shortcut, optional HKCU Run
registration, and a standard uninstaller that leaves user data untouched.
