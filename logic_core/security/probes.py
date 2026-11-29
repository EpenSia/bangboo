"""파일·시스템 정보를 읽는 부분 (Windows 전용 기능 포함).

모든 함수는 실패해도 예외를 던지지 않고 '모름'(None 등)을 돌려준다.
테스트에서는 Probes를 가짜로 바꿔 끼운다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

FILE_ATTRIBUTE_HIDDEN = 0x2


@dataclass(frozen=True)
class WebOrigin:
    """Mark of the Web: 인터넷에서 받은 파일에 Windows가 붙여 두는 출처 정보."""
    zone: int                 # 3 = 인터넷, 4 = 제한된 사이트
    host_url: str | None = None


@dataclass(frozen=True)
class Signature:
    status: str               # Valid / NotSigned / HashMismatch / NotTrusted / UnknownError ...
    signer: str | None = None


def read_web_origin(path: Path) -> WebOrigin | None:
    """파일의 Zone.Identifier(대체 데이터 스트림)를 읽는다. 없거나 Windows가 아니면 None."""
    if sys.platform != "win32":
        return None
    try:
        with open(f"{path}:Zone.Identifier", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    zone, host = None, None
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "ZoneId":
            try:
                zone = int(value.strip())
            except ValueError:
                pass
        elif key.strip() in ("HostUrl", "ReferrerUrl") and value.strip() and host is None:
            host = value.strip()
    return WebOrigin(zone, host) if zone is not None else None


def read_signature(path: Path) -> Signature | None:
    """PowerShell Get-AuthenticodeSignature로 디지털 서명을 확인한다. 실패하면 None."""
    if sys.platform != "win32":
        return None
    script = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$s = Get-AuthenticodeSignature -LiteralPath $env:BANGBOO_TARGET; "
        "@{status=[string]$s.Status; signer=if ($s.SignerCertificate) {$s.SignerCertificate.Subject} else {$null}}"
        " | ConvertTo-Json -Compress"
    )
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={**os.environ, "BANGBOO_TARGET": str(path)},   # 경로를 명령어에 끼워 넣지 않음 (특수문자 안전)
        )
        data = json.loads(done.stdout.decode("utf-8", errors="replace") or "{}")
        return Signature(str(data.get("status") or "UnknownError"), data.get("signer"))
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None


def is_hidden(path: Path) -> bool:
    try:
        attrs = getattr(os.stat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & FILE_ATTRIBUTE_HIDDEN) or path.name.startswith(".")


def read_run_entries() -> dict[str, str]:
    """레지스트리 Run/RunOnce 자동 실행 항목 {"위치\\이름": "명령"}. Windows가 아니면 빈 dict."""
    if sys.platform != "win32":
        return {}
    import winreg

    keys = [
        (winreg.HKEY_CURRENT_USER, "HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
        (winreg.HKEY_CURRENT_USER, "HKCU", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
        (winreg.HKEY_LOCAL_MACHINE, "HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run"),
        (winreg.HKEY_LOCAL_MACHINE, "HKLM", r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
    ]
    entries: dict[str, str] = {}
    for hive, label, sub in keys:
        try:
            with winreg.OpenKey(hive, sub) as key:
                i = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    entries[f"{label}\\{sub.split(chr(92))[-1]}\\{name}"] = str(value)
                    i += 1
        except OSError:
            continue
    return entries


def startup_folders() -> list[Path]:
    """시작프로그램 폴더 (사용자, 모든 사용자)."""
    folders = []
    for env, sub in (("APPDATA", r"Microsoft\Windows\Start Menu\Programs\Startup"),
                     ("PROGRAMDATA", r"Microsoft\Windows\Start Menu\Programs\StartUp")):
        base = os.environ.get(env)
        if base:
            folders.append(Path(base) / sub)
    return folders


def default_watch_folders() -> list[Path]:
    home = Path.home()
    return [home / "Downloads", home / "Desktop"]


@dataclass(frozen=True)
class ProcInfo:
    pid: int
    name: str
    path: str | None          # 실행 파일 경로 (권한이 없으면 None)
    cpu_seconds: float        # 지금까지 쓴 CPU 시간 (초)


def run_powershell_json(script: str, timeout: int = 60):
    """PowerShell을 실행해 JSON 결과를 돌려준다. 실패하면 None."""
    if sys.platform != "win32":
        return None
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; " + script],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = done.stdout.decode("utf-8", errors="replace").strip()
        return json.loads(text) if text else []
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None


def _as_list(data) -> list:
    if data is None:
        return []
    return data if isinstance(data, list) else [data]


def read_scheduled_tasks() -> dict[str, str] | None:
    """사용 중인 예약 작업 {"\\경로\\이름": "실행 명령"}. 확인 못 하면 None."""
    data = run_powershell_json(
        "Get-ScheduledTask | Where-Object { $_.State -ne 'Disabled' } | ForEach-Object { "
        "[pscustomobject]@{ Name = $_.TaskPath + $_.TaskName; "
        "Exec = (($_.Actions | Where-Object { $_.Execute } | ForEach-Object { '\"' + $_.Execute + '\" ' + $_.Arguments }) -join ' | ') } "
        "} | ConvertTo-Json -Compress"
    )
    if data is None:
        return None
    return {str(d.get("Name")): str(d.get("Exec") or "") for d in _as_list(data) if d.get("Name") and d.get("Exec")}


def read_services() -> dict[str, str] | None:
    """서비스 {"이름": "실행 경로"}. 확인 못 하면 None."""
    data = run_powershell_json("Get-CimInstance Win32_Service | Select-Object Name, PathName | ConvertTo-Json -Compress")
    if data is None:
        return None
    return {str(d.get("Name")): str(d.get("PathName") or "") for d in _as_list(data) if d.get("Name") and d.get("PathName")}


def read_processes() -> list[ProcInfo] | None:
    """실행 중인 프로세스 목록 (CPU 사용 시간 포함). 확인 못 하면 None."""
    data = run_powershell_json(
        "Get-Process | Select-Object Id, ProcessName, Path, @{n='Cpu';e={[double]$_.CPU}} | ConvertTo-Json -Compress",
        timeout=30,
    )
    if data is None:
        return None
    procs = []
    for d in _as_list(data):
        try:
            procs.append(ProcInfo(int(d["Id"]), str(d.get("ProcessName") or ""), d.get("Path") or None,
                                  float(d.get("Cpu") or 0.0)))
        except (KeyError, TypeError, ValueError):
            continue
    return procs


def read_idle_seconds() -> float | None:
    """마지막 키보드·마우스 입력 후 지난 초 (Windows 전용)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        tick = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        return ((tick - info.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return None


def terminate_process(pid: int) -> None:
    """프로세스 종료 (Windows에서는 TerminateProcess)."""
    import signal
    os.kill(pid, signal.SIGTERM)


@dataclass
class Probes:
    """스캐너가 쓰는 시스템 확인 기능 묶음 (테스트에서 바꿔 끼움)."""
    web_origin: Callable[[Path], WebOrigin | None] = read_web_origin
    signature: Callable[[Path], Signature | None] = read_signature
    hidden: Callable[[Path], bool] = is_hidden
    run_entries: Callable[[], dict[str, str]] = read_run_entries
    startup_folders: Callable[[], list[Path]] = startup_folders
    scheduled_tasks: Callable[[], dict[str, str] | None] = read_scheduled_tasks
    services: Callable[[], dict[str, str] | None] = read_services
    processes: Callable[[], list[ProcInfo] | None] = read_processes
    idle_seconds: Callable[[], float | None] = read_idle_seconds
    kill: Callable[[int], None] = terminate_process
    cpu_count: int = os.cpu_count() or 1
