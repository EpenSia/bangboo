"""Windows를 켤 때 방부도 같이 켜기 (HKCU Run 레지스트리).

- 관리자 권한이 필요 없는 '현재 사용자' 위치에 등록한다.
- 개발 중에는 pythonw.exe + run_bangboo.pyw, .exe로 만든 뒤에는 그 .exe를 등록한다.
- 방부 자신의 보안 감시는 이 등록을 '새 자동 실행'으로 볼 수 있지만,
  pythonw.exe는 정상 서명이 있어서 '낮음'으로 판단돼 알리지 않는다.
"""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "BangbooButler"


def app_base_dir() -> Path:
    """방부 폴더 (data, assets, config가 있는 곳)."""
    if getattr(sys, "frozen", False):          # PyInstaller로 만든 .exe
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")      # 콘솔 창 없이
    runner = app_base_dir() / "run_bangboo.pyw"
    return f'"{pythonw if pythonw.exists() else exe}" "{runner}"'


def _winreg():
    if sys.platform != "win32":
        return None
    import winreg
    return winreg


def is_enabled() -> bool:
    winreg = _winreg()
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
            return True
    except OSError:
        return False


def set_enabled(on: bool) -> None:
    winreg = _winreg()
    if winreg is None:
        raise OSError("자동 실행은 Windows에서만 설정할 수 있어요.")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
