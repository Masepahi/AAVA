# -*- coding: utf-8 -*-
"""Console/headless entry-point tests (no Qt event loop, no microphone, no network)."""
from __future__ import annotations

import json
from pathlib import Path

import app as app_module


def test_version_flag_prints_version_without_gui(capsys):
    rc = app_module.main(["--version"])
    assert rc == 0
    out = capsys.readouterr().out
    assert out.startswith("AAVA ")


def test_self_check_writes_diagnostics_report(tmp_path: Path):
    data_dir = tmp_path / "data"
    report_path = tmp_path / "report.json"
    rc = app_module.main(["--self-check", str(report_path), "--data-dir", str(data_dir)])
    assert rc == 0
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["errors"] == []
    checks = report["checks"]
    assert Path(checks["paths"]["data_dir"]) == data_dir.resolve()
    assert checks["paths"]["icon_present"] is True
    assert "python" in checks["libraries"] and "ctranslate2" in checks["libraries"]
    assert "cuda_available" in checks["hardware"] and "recommended_model" in checks["hardware"]
    assert "input_count" in checks["audio"]
    assert isinstance(checks["models"]["installed"], list)
    assert data_dir.is_dir()  # directory structure was created for the resolved data dir


def test_self_check_usage_error_when_path_missing(capsys):
    rc = app_module.main(["--self-check"])
    assert rc == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_download_model_rejects_unknown_model_without_network(tmp_path: Path, capsys):
    rc = app_module.main(["--download-model", "not-a-real-model", "--data-dir", str(tmp_path / "d")])
    assert rc == 2
    out = capsys.readouterr().out
    assert "models:" in out and "large-v3-turbo" in out
    assert not (tmp_path / "d" / "models" / "not-a-real-model").exists()


def test_download_model_already_installed_is_noop(tmp_path: Path, capsys):
    data_dir = tmp_path / "data"
    model_dir = data_dir / "models" / "small"
    model_dir.mkdir(parents=True)
    for name in ("config.json", "model.bin", "tokenizer.json", "vocabulary.json"):
        (model_dir / name).write_text("{}", encoding="utf-8")
    rc = app_module.main(["--download-model", "small", "--data-dir", str(data_dir)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "already installed" in out
    assert str(model_dir) in out
