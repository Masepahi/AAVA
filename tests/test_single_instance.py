# -*- coding: utf-8 -*-
"""Single-instance guard tests using real cross-process named-pipe messages."""
from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

from aava.single_instance import SingleInstanceServer, notify_existing_instance

ROOT = Path(__file__).resolve().parent.parent


def _name() -> str:
    return f"AAVA_Test_{uuid.uuid4().hex[:12]}"


def _spawn_notifier(name: str, timeout_ms: int = 1500) -> subprocess.Popen:
    code = (
        "import sys; from aava.single_instance import notify_existing_instance as n; "
        "sys.exit(0 if n(sys.argv[1], int(sys.argv[2])) else 3)"
    )
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.Popen(
        [sys.executable, "-c", code, name, str(timeout_ms)],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def test_notify_returns_false_when_no_instance_exists():
    assert notify_existing_instance(_name(), timeout_ms=80) is False


def test_second_process_notifies_running_server(qapp, qtbot):
    name = _name()
    server = SingleInstanceServer(name)
    proc = None
    try:
        with qtbot.waitSignal(server.show_requested, timeout=8000):
            proc = _spawn_notifier(name)
        assert proc.wait(timeout=5) == 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
        server.close()
        qtbot.wait(80)


def test_repeated_second_processes_each_notify_server(qapp, qtbot):
    name = _name()
    server = SingleInstanceServer(name)
    try:
        for _ in range(3):
            with qtbot.waitSignal(server.show_requested, timeout=8000):
                proc = _spawn_notifier(name)
            assert proc.wait(timeout=5) == 0
            qtbot.wait(80)
    finally:
        server.close()
        qtbot.wait(80)
    assert notify_existing_instance(name, timeout_ms=100) is False


def test_new_server_can_reuse_name_after_close(qapp, qtbot):
    name = _name()
    first = SingleInstanceServer(name)
    first.close()
    qtbot.wait(120)
    second = SingleInstanceServer(name)
    proc = None
    try:
        with qtbot.waitSignal(second.show_requested, timeout=8000):
            proc = _spawn_notifier(name)
        assert proc.wait(timeout=5) == 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
        second.close()
        qtbot.wait(80)
