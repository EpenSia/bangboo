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
    parent_pid: int | None = None     # 이 프로그램을 실행한 프로그램
    command_line: str | None = None   # 실행할 때 준 명령 (권한이 없으면 None)


@dataclass(frozen=True)
class Connection:
    """인터넷 연결 하나 (TCP, 연결된 상태)."""
    pid: int
    remote_ip: str
    remote_port: int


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
    """실행 중인 프로세스 목록 (CPU 사용 시간, 실행한 프로그램, 명령 포함). 확인 못 하면 None."""
    data = run_powershell_json(
        "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, ExecutablePath, CommandLine, "
        "@{n='Cpu';e={([double]$_.KernelModeTime + [double]$_.UserModeTime) / 1e7}} | ConvertTo-Json -Compress",
        timeout=30,
    )
    if data is None:
        return None
    procs = []
    for d in _as_list(data):
        try:
            name = str(d.get("Name") or "")
            if name.lower().endswith(".exe"):
                name = name[:-4]
            cmd = d.get("CommandLine")
            procs.append(ProcInfo(int(d["ProcessId"]), name, d.get("ExecutablePath") or None,
                                  float(d.get("Cpu") or 0.0), int(d.get("ParentProcessId") or 0) or None,
                                  str(cmd)[:1000] if cmd else None))
        except (KeyError, TypeError, ValueError):
            continue
    return procs


def read_gpu_usage() -> dict[int, float] | None:
    """프로세스별 GPU 사용률(%) — 엔진(3D·Compute·Video…) 중 가장 많이 쓰는 값. 확인 못 하면 None.
    성능 카운터 이름('GPU Engine')은 Windows 언어에 따라 번역될 수 있어서, 이름이 바뀌지 않는 WMI 클래스로 읽는다."""
    data = run_powershell_json(
        "Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction SilentlyContinue | "
        "Where-Object { $_.UtilizationPercentage -gt 1 } | "
        "ForEach-Object { [pscustomobject]@{ I = $_.Name; V = [double]$_.UtilizationPercentage } } | ConvertTo-Json -Compress",
        timeout=20,
    )
    if data is None:
        return None
    return gpu_by_pid(_as_list(data))


def gpu_by_pid(samples: list[dict]) -> dict[int, float]:
    """'pid_1234_luid_0x..._engtype_Compute_0' 같은 이름 → {1234: 최대 사용률}."""
    usage: dict[int, float] = {}
    for d in samples:
        name = str(d.get("I") or "")
        if not name.startswith("pid_"):
            continue
        try:
            pid = int(name.split("_")[1])
            value = float(d.get("V") or 0)
        except (IndexError, ValueError):
            continue
        usage[pid] = max(usage.get(pid, 0.0), min(100.0, value))
    return usage


def read_connections() -> list[Connection] | None:
    """연결된 TCP 연결 (어느 프로그램이 어디에). 확인 못 하면 None."""
    data = run_powershell_json(
        "Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue | "
        "Select-Object OwningProcess, RemoteAddress, RemotePort | ConvertTo-Json -Compress",
        timeout=20,
    )
    if data is None:
        return None
    out = []
    for d in _as_list(data):
        try:
            out.append(Connection(int(d["OwningProcess"]), str(d["RemoteAddress"]), int(d["RemotePort"])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def read_dns_cache() -> dict[str, set[str]] | None:
    """최근에 찾아본 도메인 {IP: {도메인, …}} — 연결된 IP가 어떤 도메인이었는지 알기 위해. 확인 못 하면 None."""
    data = run_powershell_json(
        "Get-DnsClientCache -ErrorAction SilentlyContinue | Where-Object { $_.Type -in 1, 28 } | "
        "Select-Object Entry, Data | ConvertTo-Json -Compress",
        timeout=20,
    )
    if data is None:
        return None
    out: dict[str, set[str]] = {}
    for d in _as_list(data):
        ip, name = str(d.get("Data") or ""), str(d.get("Entry") or "").lower().rstrip(".")
        if ip and name:
            out.setdefault(ip, set()).add(name)
    return out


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
    gpu_usage: Callable[[], dict[int, float] | None] = read_gpu_usage
    connections: Callable[[], list[Connection] | None] = read_connections
    dns_cache: Callable[[], dict[str, set[str]] | None] = read_dns_cache
    kill: Callable[[int], None] = terminate_process
    cpu_count: int = os.cpu_count() or 1
