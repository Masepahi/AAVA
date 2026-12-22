"""Input device enumeration, selection and Persian error messages."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

logger = logging.getLogger("aava.audio.devices")

_HOST_ORDER = {"Windows WASAPI": 0, "Windows DirectSound": 1, "MME": 2, "Windows WDM-KS": 3}


@dataclass(frozen=True)
class DeviceInfo:
    index: int
    name: str
    hostapi: int
    hostapi_name: str
    default_samplerate: float
    max_input_channels: int
    is_default: bool = False

    @property
    def key(self) -> str:
        return f"{self.hostapi_name}|{self.name}"

    @property
    def display_name(self) -> str:
        if self.hostapi_name:
            return f"{self.name} ({self.hostapi_name})"
        return self.name

    @property
    def short_name(self) -> str:
        return self.name


@dataclass(frozen=True)
class AudioErrorInfo:
    message_fa: str
    open_privacy: bool = False


def _sd():
    import sounddevice as sd

    return sd


def _hostapi_names(sd) -> list[str]:
    try:
        return [str(h.get("name", "")) for h in sd.query_hostapis()]
    except Exception:
        return []


def list_input_devices() -> list[DeviceInfo]:
    """Return all capture-capable devices, best candidates first."""
    try:
        sd = _sd()
        devices = list(sd.query_devices())
        hostapis = list(sd.query_hostapis())
    except Exception as exc:
        logger.error("device_enumeration_failed", extra={"error": str(exc)})
        return []

    default_indices: set[int] = set()
    try:
        default_in = sd.default.device[0]
        if default_in is not None and int(default_in) >= 0:
            default_indices.add(int(default_in))
    except Exception:
        pass
    for api in hostapis:
        idx = api.get("default_input_device", -1)
        if idx is not None and int(idx) >= 0 and api.get("name") in ("Windows WASAPI", "MME"):
            default_indices.add(int(idx))

    result: list[DeviceInfo] = []
    for idx, raw in enumerate(devices):
        try:
            channels = int(raw.get("max_input_channels", 0))
        except Exception:
            continue
        if channels <= 0:
            continue
        name = str(raw.get("name", "")).strip() or f"Device {idx}"
        api_index = int(raw.get("hostapi", 0))
        api_name = str(hostapis[api_index].get("name", "")) if 0 <= api_index < len(hostapis) else ""
        result.append(
            DeviceInfo(
                index=idx,
                name=name,
                hostapi=api_index,
                hostapi_name=api_name,
                default_samplerate=float(raw.get("default_samplerate", 48000) or 48000),
                max_input_channels=channels,
                is_default=idx in default_indices,
            )
        )
    result.sort(key=lambda d: (_HOST_ORDER.get(d.hostapi_name, 9), not d.is_default, d.name.lower(), d.index))
    return result


def default_input_device(devices: list[DeviceInfo] | None = None) -> DeviceInfo | None:
    """Pick the system default capture device, preferring WASAPI shared mode."""
    items = list_input_devices() if devices is None else devices
    if not items:
        return None
    for dev in items:
        if dev.hostapi_name == "Windows WASAPI" and dev.is_default:
            return dev
    for dev in items:
        if dev.is_default:
            return dev
    for dev in items:
        if dev.hostapi_name == "Windows WASAPI":
            return dev
    return items[0]


def find_input_device(key: str | None, devices: list[DeviceInfo] | None = None) -> DeviceInfo | None:
    if not key:
        return None
    items = list_input_devices() if devices is None else devices
    for dev in items:
        if dev.key == key:
            return dev
    return None


def resolve_input_device(key: str | None = None, devices: list[DeviceInfo] | None = None) -> DeviceInfo | None:
    """Resolve a stored device key; fall back to the system default if it vanished."""
    items = list_input_devices() if devices is None else devices
    if key:
        exact = find_input_device(key, items)
        if exact is not None:
            return exact
        logger.warning("selected_microphone_unavailable_fallback_default")
    return default_input_device(items)


def describe_audio_error(exc: BaseException | str) -> AudioErrorInfo:
    text = str(exc).lower()
    if any(token in text for token in ("invalid device", "device unavailable", "invalid number of channels",
                                       "no default input", "device index", "not found", "illegal combination")):
        return AudioErrorInfo(
            "میکروفون انتخاب‌شده در دسترس نیست یا قطع شده است. اتصال آن را بررسی کنید یا میکروفون دیگری انتخاب کنید.",
            open_privacy=False,
        )
    if any(token in text for token in ("unanticipated host error", "access", "permission", "denied",
                                       "busy", "unavailable", "exclusive", "-9999", "-9996")):
        return AudioErrorInfo(
            "دسترسی به میکروفون ممکن نشد؛ ممکن است میکروفون اشغال باشد یا دسترسی آن در تنظیمات ویندوز غیرفعال شده باشد.",
            open_privacy=True,
        )
    if any(token in text for token in ("no input", "no device", "portaudio", "stream")):
        return AudioErrorInfo(
            "میکروفون در دسترس نیست. اتصال میکروفون را بررسی کنید و در صورت نیاز دسترسی میکروفون را در ویندوز فعال کنید.",
            open_privacy=True,
        )
    return AudioErrorInfo(
        "خطایی در ضبط صدا رخ داد. اتصال میکروفون و تنظیمات دسترسی ویندوز را بررسی کنید.",
        open_privacy=True,
    )


def open_microphone_privacy_settings() -> bool:
    """Open the Windows microphone privacy page. Returns True if launched."""
    try:
        if os.name == "nt":
            os.startfile("ms-settings:privacy-microphone")  # type: ignore[attr-defined]
            return True
    except Exception as exc:
        logger.warning("open_privacy_settings_failed", extra={"error": str(exc)})
    return False
