"""Microphone capture primitives."""
from .devices import (
    AudioErrorInfo,
    DeviceInfo,
    default_input_device,
    describe_audio_error,
    find_input_device,
    list_input_devices,
    open_microphone_privacy_settings,
    resolve_input_device,
)
from .recorder import AudioRecorder, RecorderBusyError, RecordingError, RecordingResult

__all__ = [
    "AudioErrorInfo", "DeviceInfo", "default_input_device", "describe_audio_error",
    "find_input_device", "list_input_devices", "open_microphone_privacy_settings",
    "resolve_input_device", "AudioRecorder", "RecorderBusyError", "RecordingError",
    "RecordingResult",
]
