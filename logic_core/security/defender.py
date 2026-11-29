"""Windows Defender 상태 확인: 실시간 보호가 꺼져 있으면 알린다.

- Get-MpComputerStatus로 확인 (PowerShell, 1~2초 걸려서 배경 스레드에서 30분마다)
- 다른 백신을 쓰는 중이면 Defender가 '수동(Passive) 모드'가 되는데, 이때는 정상이므로 알리지 않는다.
- 확인 자체가 안 되면(Defender가 꺼졌거나 다른 백신이 대신함) 조용히 넘어간다. 틀린 경고를 하지 않기 위해.
- 크레딧·인터넷 모두 쓰지 않음.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from logic_core.triggers import Notice

SIGNATURE_OLD_DAYS = 7
REFRESH_EVERY = timedelta(minutes=30)


@dataclass(frozen=True)
class DefenderStatus:
    realtime: bool | None             # 실시간 보호 켜짐?
    running_mode: str | None = None   # Normal / Passive Mode / EDR Block Mode ...
    signature_age_days: int | None = None

    @property
    def other_antivirus(self) -> bool:
        """다른 백신이 주 백신이라 Defender가 물러나 있는 상태."""
        return bool(self.running_mode) and "passive" in self.running_mode.lower()

    def summary(self) -> str:
        if self.other_antivirus:
            return "다른 백신 사용 중 (Defender는 보조 모드)"
        if self.realtime is True:
            age = f", 백신 정의 {self.signature_age_days}일 전 업데이트" if self.signature_age_days is not None else ""
            return f"실시간 보호 켜짐{age}"
        if self.realtime is False:
            return "실시간 보호 꺼짐!"
        return "확인하지 못함"


def read_defender_status() -> DefenderStatus | None:
    if sys.platform != "win32":
        return None
    script = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-MpComputerStatus | Select-Object RealTimeProtectionEnabled, AMRunningMode, AntivirusSignatureAge"
        " | ConvertTo-Json -Compress"
    )
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return parse_status(done.stdout.decode("utf-8", errors="replace"))
    except (OSError, subprocess.SubprocessError):
        return None


def parse_status(text: str) -> DefenderStatus | None:
    try:
        data = json.loads(text.strip() or "null")
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    realtime = data.get("RealTimeProtectionEnabled")
    age = data.get("AntivirusSignatureAge")
    return DefenderStatus(
        realtime=realtime if isinstance(realtime, bool) else None,
        running_mode=data.get("AMRunningMode"),
        signature_age_days=int(age) if isinstance(age, (int, float)) and age < 10_000 else None,
    )


class DefenderStatusCache:
    """30분마다 배경에서 상태를 새로 읽어 둔다 (화면이 멈추지 않게)."""

    def __init__(self, fetch: Callable[[], DefenderStatus | None] = read_defender_status,
                 refresh_every: timedelta = REFRESH_EVERY):
        self.fetch = fetch
        self.refresh_every = refresh_every
        self.status: DefenderStatus | None = None
        self.checked_at: datetime | None = None
        self._thread: threading.Thread | None = None

    def get(self, now: datetime | None = None) -> DefenderStatus | None:
        now = now or datetime.now()
        stale = self.checked_at is None or now - self.checked_at >= self.refresh_every
        if stale and (self._thread is None or not self._thread.is_alive()):
            self._thread = threading.Thread(target=self._refresh, args=(now,), daemon=True)
            self._thread.start()
        return self.status

    def _refresh(self, now: datetime) -> None:
        try:
            self.status = self.fetch()
        except Exception:
            self.status = None
        self.checked_at = now


class DefenderTrigger:
    """보안 감시를 켠 주인에게만: 실시간 보호가 꺼져 있으면(하루 한 번), 백신 정의가 오래됐으면(하루 한 번) 알림."""

    def __init__(self, cache: DefenderStatusCache, is_enabled: Callable[[], bool]):
        self.cache = cache
        self.is_enabled = is_enabled

    def check(self, now: datetime) -> list[Notice]:
        if not self.is_enabled():
            return []
        status = self.cache.get(now)
        if status is None or status.other_antivirus:
            return []
        day = now.date().isoformat()
        if status.realtime is False:
            return [Notice(
                id=f"defender-off:{day}",
                text=("주인님, Windows Defender 실시간 보호가 꺼져 있어요! 지금은 악성 파일이 들어와도 자동으로 막아 주지 못해요. "
                      "'Windows 보안' 앱 → 바이러스 및 위협 방지 → 설정 관리에서 실시간 보호를 켜 주세요."),
                emotion="angry", priority="warn",
            )]
        if status.signature_age_days is not None and status.signature_age_days >= SIGNATURE_OLD_DAYS:
            return [Notice(
                id=f"defender-old:{day}",
                text=(f"Windows Defender 백신 정의가 {status.signature_age_days}일 동안 업데이트되지 않았어요. "
                      "새 악성코드를 못 알아볼 수 있으니 Windows 업데이트를 확인해 주세요."),
                emotion="confused", priority="info",
            )]
        return []
