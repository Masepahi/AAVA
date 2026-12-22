"""Speech model catalogue and one-time offline download management."""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from ..paths import AppPaths, model_files_present

logger = logging.getLogger("aava.models")


@dataclass(frozen=True)
class ModelSpec:
    id: str
    repo_id: str
    label_fa: str
    description_fa: str
    approx_bytes: int
    preferred_on_gpu: bool = False
    preferred_on_cpu: bool = False

    @property
    def approx_label_fa(self) -> str:
        gb = self.approx_bytes / (1024 ** 3)
        digits = str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")
        if gb >= 1:
            return f"حدود {gb:.1f} گیگابایت".translate(digits)
        return f"حدود {round(self.approx_bytes / (1024 ** 2))} مگابایت".translate(digits)


MODEL_SPECS: dict[str, ModelSpec] = {
    "large-v3": ModelSpec(
        id="large-v3",
        repo_id="Systran/faster-whisper-large-v3",
        label_fa="دقت بالا (Large V3) — دقیق‌ترین",
        description_fa="بهترین دقت برای گفتار سریع و محاوره‌ای؛ کمی کندتر و نیازمند دریافت حدود ۳ گیگابایت",
        approx_bytes=3_087_000_000,
        preferred_on_gpu=True,
    ),
    "large-v3-turbo": ModelSpec(
        id="large-v3-turbo",
        repo_id="mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        label_fa="سریع (Large V3 Turbo) — متعادل",
        description_fa="حدود دو برابر سریع‌تر از Large V3؛ دقت کمتر در گفتار خیلی سریع",
        approx_bytes=1_619_000_000,
    ),
    "medium": ModelSpec(
        id="medium",
        repo_id="Systran/faster-whisper-medium",
        label_fa="متوسط (Medium) — متعادل",
        description_fa="دقت خوب با مصرف حافظه کمتر",
        approx_bytes=1_530_000_000,
    ),
    "small": ModelSpec(
        id="small",
        repo_id="Systran/faster-whisper-small",
        label_fa="کوچک (Small) — سریع",
        description_fa="سریع‌ترین گزینه؛ مناسب پردازش با CPU و سخت‌افزار ضعیف‌تر",
        approx_bytes=486_000_000,
        preferred_on_cpu=True,
    ),
}

DEFAULT_GPU_MODEL = "large-v3"
DEFAULT_CPU_MODEL = "small"


def recommended_model(cuda_available: bool) -> str:
    return DEFAULT_GPU_MODEL if cuda_available else DEFAULT_CPU_MODEL


def get_spec(model_id: str) -> ModelSpec:
    if model_id not in MODEL_SPECS:
        raise ValueError(f"unknown model: {model_id}")
    return MODEL_SPECS[model_id]


class ModelManager:
    """Checks and downloads CTranslate2 Whisper models into the local data dir.

    ``snapshot_download`` is imported lazily so the GUI can start without
    importing the Hugging Face stack. Downloads only happen when :meth:`download`
    is explicitly called (first-run setup or a user-requested model change).
    """

    def __init__(self, paths: AppPaths):
        self.paths = paths

    def model_dir(self, model_id: str) -> Path:
        if model_id not in MODEL_SPECS:
            raise ValueError(f"unknown model: {model_id}")
        return self.paths.model_dir(model_id)

    def is_installed(self, model_id: str) -> bool:
        try:
            return model_files_present(self.model_dir(model_id))
        except ValueError:
            return False

    def installed_models(self) -> list[str]:
        return [m for m in MODEL_SPECS if self.is_installed(m)]

    def size_bytes(self, model_id: str) -> int:
        folder = self.model_dir(model_id)
        if not folder.exists():
            return 0
        total = 0
        for path in folder.rglob("*"):
            if path.is_file():
                try:
                    total += path.stat().st_size
                except OSError:
                    pass
        return total

    def download(self, model_id: str, progress=None) -> Path:
        """Download a model. Blocking; call from a worker thread.

        Partial downloads are kept on failure so a later retry can resume.
        """
        spec = get_spec(model_id)
        dest = self.model_dir(model_id)
        dest.mkdir(parents=True, exist_ok=True)
        if self.is_installed(model_id):
            return dest

        logger.info("model_download_start", extra={"model": model_id, "repo": spec.repo_id})
        from huggingface_hub import snapshot_download  # lazy import

        snapshot_download(
            repo_id=spec.repo_id,
            local_dir=str(dest),
            allow_patterns=[
                "config.json",
                "preprocessor_config.json",
                "model.bin",
                "tokenizer.json",
                "vocabulary.*",
            ],
        )
        if not model_files_present(dest):
            raise RuntimeError("downloaded model is incomplete")
        # The hub cache inside local_dir only holds download metadata.
        cache = dest / ".cache"
        if cache.exists():
            shutil.rmtree(cache, ignore_errors=True)
        logger.info("model_download_complete", extra={"model": model_id})
        return dest
