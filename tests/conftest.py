"""Shared pytest configuration.

UI tests run with Qt's offscreen platform so they never steal focus from the
desktop. Live desktop/microphone checks are explicitly opted into.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from aava.paths import AppPaths  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def app_paths(tmp_path: Path) -> AppPaths:
    return AppPaths.create(tmp_path / "AAVA-test-data")


@pytest.fixture(scope="session")
def persian_fixture_wav() -> Path:
    path = FIXTURES / "fa_sample.wav"
    if not path.is_file():
        pytest.skip("Persian audio fixture is missing")
    return path


def pytest_collection_modifyitems(config, items):
    live_enabled = os.environ.get("AAVA_LIVE_TESTS") == "1"
    for item in items:
        if "live" in item.keywords and not live_enabled:
            item.add_marker(pytest.mark.skip(reason="live desktop test: set AAVA_LIVE_TESTS=1 to enable"))
