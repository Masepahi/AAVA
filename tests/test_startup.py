# -*- coding: utf-8 -*-
"""Start-with-Windows registry integration tests (no administrator rights needed)."""
from __future__ import annotations

import os
import sys
import uuid

import pytest

from aava.settings.startup import RUN_KEY, StartupManager, build_startup_command


def test_build_startup_command_frozen_quotes_path_and_hidden_flag():
    cmd = build_startup_command(executable=r"C:\Program Files\AAVA\AAVA.exe", frozen=True)
    assert cmd == '"C:\\Program Files\\AAVA\\AAVA.exe" --hidden'


def test_build_startup_command_source_uses_pythonw_when_available(tmp_path):
    fake_python = tmp_path / "python.exe"
    fake_python.write_text("")
    (tmp_path / "pythonw.exe").write_text("")
    script = tmp_path / "my app.py"
    script.write_text("")
    cmd = build_startup_command(
        executable=fake_python, frozen=False, script=script, python_executable=fake_python
    )
    assert "pythonw.exe" in cmd
    assert f'"{script}"' in cmd
    assert cmd.endswith(" --hidden")


def test_build_startup_command_source_falls_back_to_python(tmp_path):
    fake_python = tmp_path / "python.exe"
    fake_python.write_text("")
    script = tmp_path / "app.py"
    script.write_text("")
    cmd = build_startup_command(executable=fake_python, frozen=False, script=script, python_executable=fake_python)
    assert cmd.startswith(f'"{fake_python}"')


@pytest.mark.skipif(os.name != "nt", reason="Windows registry test")
def test_startup_registry_roundtrip_with_test_value():
    name = f"AAVA_Test_{uuid.uuid4().hex[:10]}"
    mgr = StartupManager(value_name=name, command='"C:\\Test Path\\AAVA.exe" --hidden')
    try:
        assert mgr.is_enabled() is False
        ok, msg = mgr.set_enabled(True)
        assert ok, msg
        assert mgr.is_enabled() is True
        assert mgr.current_command() == '"C:\\Test Path\\AAVA.exe" --hidden'
        ok, msg = mgr.set_enabled(False)
        assert ok, msg
        assert mgr.is_enabled() is False
        assert mgr.current_command() is None
        # disabling twice is harmless
        ok, msg = mgr.set_enabled(False)
        assert ok
    finally:
        mgr.set_enabled(False)


@pytest.mark.skipif(os.name != "nt", reason="Windows registry test")
def test_startup_default_command_mentions_app_and_hidden_flag():
    mgr = StartupManager(value_name="AAVA_Test_CommandOnly")
    assert mgr.command.endswith(" --hidden")
    if getattr(sys, "frozen", False):
        assert ".exe" in mgr.command.lower()
    else:
        assert "app.py" in mgr.command


@pytest.mark.skipif(os.name != "nt", reason="Windows registry test")
def test_startup_registry_failure_is_reported_in_persian(monkeypatch):
    import winreg

    def boom(*args, **kwargs):
        raise PermissionError("access denied simulated")

    monkeypatch.setattr(winreg, "SetValueEx", boom)
    mgr = StartupManager(value_name="AAVA_Test_Failure", command='"C:\\AAVA.exe" --hidden')
    ok, message = mgr.set_enabled(True)
    assert ok is False
    assert "ویندوز" in message and "ناموفق" in message
