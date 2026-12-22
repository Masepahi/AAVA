"""Start with Windows via the per-user HKCU Run registry key."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger("aava.startup")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE_NAME = "AAVA"


def build_startup_command(
    executable: str | Path | None = None,
    frozen: bool | None = None,
    script: str | Path | None = None,
    python_executable: str | Path | None = None,
) -> str:
    """Return the quoted command Windows should launch at sign-in."""
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if frozen:
        exe = Path(executable or sys.executable).resolve()
        return f'"{exe}" --hidden'
    if script is None:
        script = Path(__file__).resolve().parents[2] / "app.py"
    py = Path(python_executable or sys.executable).resolve()
    pythonw = py.with_name("pythonw.exe")
    if pythonw.exists():
        py = pythonw
    return f'"{py}" "{Path(script).resolve()}" --hidden'


class StartupManager:
    def __init__(
        self,
        value_name: str = STARTUP_VALUE_NAME,
        run_key: str = RUN_KEY,
        command: str | None = None,
    ):
        self.value_name = value_name
        self.run_key = run_key
        self._command = command or build_startup_command()

    @property
    def command(self) -> str:
        return self._command

    def set_enabled(self, enabled: bool) -> tuple[bool, str]:
        if os.name != "nt":
            return (not enabled), ("اجرای خودکار با ویندوز فقط در ویندوز پشتیبانی می‌شود." if enabled else "")
        try:
            import winreg

            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.run_key, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    winreg.SetValueEx(key, self.value_name, 0, winreg.REG_SZ, self._command)
                else:
                    try:
                        winreg.DeleteValue(key, self.value_name)
                    except FileNotFoundError:
                        pass
            logger.info("startup_registration_updated", extra={"enabled": bool(enabled)})
            return True, ""
        except OSError as exc:
            logger.warning("startup_registration_failed", extra={"error": str(exc)})
            return False, "ثبت اجرای خودکار با ویندوز ناموفق بود. دسترسی به تنظیمات کاربری ویندوز را بررسی کنید."

    def is_enabled(self) -> bool:
        if os.name != "nt":
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.run_key, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, self.value_name)
                return bool(value)
        except OSError:
            return False

    def current_command(self) -> str | None:
        if os.name != "nt":
            return None
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.run_key, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, self.value_name)
                return str(value)
        except OSError:
            return None
