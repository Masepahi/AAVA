"""Tiny separate-process text target used by live injection checks.

Usage: python typing_target.py <status.json>
The helper writes its HWND and current text to the JSON file every 100 ms so a
test process can verify real Unicode SendInput into another Windows process.
"""
from __future__ import annotations

import json
import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QPlainTextEdit


def main() -> int:
    status_path = sys.argv[1]
    app = QApplication(sys.argv[:1])
    edit = QPlainTextEdit()
    edit.setWindowTitle("AAVA Typing Target")
    edit.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    edit.resize(560, 200)
    edit.show()
    edit.raise_()
    edit.activateWindow()

    def write_status() -> None:
        payload = {"hwnd": int(edit.winId()), "pid": os.getpid(), "text": edit.toPlainText(), "active": bool(edit.isActiveWindow())}
        tmp = status_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            os.replace(tmp, status_path)
        except OSError:
            pass

    timer = QTimer()
    timer.setInterval(100)
    timer.timeout.connect(write_status)
    timer.start()
    QTimer.singleShot(25000, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
