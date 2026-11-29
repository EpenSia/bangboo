"""PC 청소: 임시 파일(%TEMP%) 정리 + 메모리(RAM) 사용 현황.

'메모리 정리'에 대해 솔직하게:
- 임시 파일 정리는 '디스크' 공간을 비우는 일이다. 효과가 확실하다.
- RAM은 Windows가 알아서 관리한다. 쓰지 않는 RAM을 억지로 비우는 '메모리 청소' 프로그램은
  효과가 잠깐이고 오히려 느려질 수 있다. 그래서 방부는 RAM을 강제로 비우지 않고,
  어떤 프로그램이 많이 쓰는지 알려 줘서 주인이 직접 끌 수 있게 한다.

안전 원칙
- 정해진 임시 폴더 안에서만 지운다. 바로가기(심볼릭 링크·정션)를 따라 밖으로 나가지 않는다.
- 최근 파일(기본 3일 이내)은 지우지 않는다. 지금 설치 중이거나 실행 중인 프로그램이 쓰고 있을 수 있어서.
- 쓰고 있는(잠긴) 파일은 건너뛴다.
- 대화로 시키면 '승인 필수'. 자동 정리는 주인이 설정에서 직접 켰을 때만.
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from logic_core.logs import get_logger
from logic_core.tools import Tool, ToolError
from logic_core.triggers import Notice

DEFAULT_MIN_AGE_DAYS = 3


def temp_roots() -> list[Path]:
    roots = [Path(tempfile.gettempdir())]
    windir = os.environ.get("WINDIR")
    if windir:
        win_temp = Path(windir) / "Temp"
        if win_temp.is_dir() and os.access(win_temp, os.W_OK):
            roots.append(win_temp)
    unique = []
    for r in roots:
        if r.resolve() not in [u.resolve() for u in unique]:
            unique.append(r)
    return unique


def _is_link(path: Path) -> bool:
    try:
        return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())
    except OSError:
        return True   # 확인이 안 되면 위험하다고 보고 건너뜀


def _inside(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath([str(path.resolve()), str(root.resolve())]) == str(root.resolve())
    except (OSError, ValueError):
        return False


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


@dataclass
class CleanupReport:
    files: int = 0
    bytes: int = 0
    skipped_recent: int = 0
    failed: int = 0              # 쓰고 있어서 못 지운 파일
    removed_dirs: int = 0
    finished_at: str = ""

    def summary(self, done: bool) -> str:
        verb = "정리했어요" if done else "정리할 수 있어요"
        text = f"임시 파일 {self.files:,}개, {human_size(self.bytes)}를 {verb}."
        if done and self.failed:
            text += f" 쓰고 있는 파일 {self.failed:,}개는 건너뛰었어요."
        return text


def _walk_old_files(root: Path, cutoff: datetime):
    """root 안의 오래된 파일을 (경로, 크기)로 돌려준다. 링크는 따라가지 않음."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        dirnames[:] = [d for d in dirnames if not _is_link(here / d)]
        for name in filenames:
            p = here / name
            try:
                if _is_link(p):
                    continue
                st = p.stat()
            except OSError:
                continue
            yield p, st.st_size, datetime.fromtimestamp(st.st_mtime) < cutoff


def analyze(roots: list[Path] | None = None, min_age_days: int = DEFAULT_MIN_AGE_DAYS,
            now: datetime | None = None) -> CleanupReport:
    roots = temp_roots() if roots is None else roots
    cutoff = (now or datetime.now()) - timedelta(days=min_age_days)
    report = CleanupReport()
    for root in roots:
        if not root.is_dir():
            continue
        for _, size, old in _walk_old_files(root, cutoff):
            if old:
                report.files += 1
                report.bytes += size
            else:
                report.skipped_recent += 1
    return report


def clean(roots: list[Path] | None = None, min_age_days: int = DEFAULT_MIN_AGE_DAYS, now: datetime | None = None,
          remove: Callable[[Path], None] = lambda p: p.unlink()) -> CleanupReport:
    roots = temp_roots() if roots is None else roots
    now = now or datetime.now()
    cutoff = now - timedelta(days=min_age_days)
    report = CleanupReport()
    for root in roots:
        if not root.is_dir():
            continue
        touched: set[Path] = set()   # 파일을 지운 폴더 (비면 같이 정리)
        for path, size, old in list(_walk_old_files(root, cutoff)):
            if not old:
                report.skipped_recent += 1
                continue
            if not _inside(path, root):
                continue
            try:
                remove(path)
                report.files += 1
                report.bytes += size
                touched.add(path.parent)
            except OSError:
                report.failed += 1   # 실행 중인 프로그램이 쓰는 파일 등
        # 비게 된 폴더 정리 (안쪽부터). 우리가 비운 폴더이거나 오래된 빈 폴더만. 임시 폴더 자체는 지우지 않음
        for dirpath, _, _ in sorted(os.walk(root, followlinks=False), key=lambda w: -len(w[0])):
            d = Path(dirpath)
            if d == root or _is_link(d) or not _inside(d, root):
                continue
            try:
                if any(d.iterdir()):
                    continue
                if d in touched or datetime.fromtimestamp(d.stat().st_mtime) < cutoff:
                    d.rmdir()
                    report.removed_dirs += 1
                    touched.add(d.parent)
            except OSError:
                continue
    report.finished_at = now.isoformat(timespec="seconds")
    return report


# ── 메모리(RAM) 현황 ──────────────────────────────────────
@dataclass
class MemoryStatus:
    total: int
    used: int
    top: list[tuple[str, int]] = field(default_factory=list)   # (프로그램 이름, 사용량)

    @property
    def percent(self) -> int:
        return round(self.used / self.total * 100) if self.total else 0

    def summary(self) -> str:
        text = f"메모리 {human_size(self.used)} / {human_size(self.total)} 사용 중 ({self.percent}%)"
        if self.top:
            text += ". 많이 쓰는 프로그램: " + ", ".join(f"{n} {human_size(b)}" for n, b in self.top)
        return text


def read_memory_status() -> MemoryStatus | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return None
        status = MemoryStatus(total=m.ullTotalPhys, used=m.ullTotalPhys - m.ullAvailPhys)
    except Exception:
        return None
    from logic_core.security.probes import run_powershell_json
    data = run_powershell_json(
        "Get-Process | Group-Object ProcessName | ForEach-Object { [pscustomobject]@{ Name = $_.Name; "
        "WS = ($_.Group | Measure-Object WorkingSet64 -Sum).Sum } } | Sort-Object WS -Descending | "
        "Select-Object -First 5 | ConvertTo-Json -Compress", timeout=30,
    )
    if isinstance(data, dict):
        data = [data]
    status.top = [(str(d.get("Name")), int(d.get("WS") or 0)) for d in (data or []) if d.get("Name")]
    return status


# ── 도구 ──────────────────────────────────────────────────
def make_cleanup_tool(get_min_age: Callable[[], int] = lambda: DEFAULT_MIN_AGE_DAYS,
                      roots: Callable[[], list[Path]] = temp_roots,
                      on_done: Callable[[CleanupReport], None] | None = None) -> Tool:
    def describe(_args: dict) -> str:
        plan = analyze(roots(), get_min_age())
        return (f"{get_min_age()}일 넘은 임시 파일을 정리할게요. 예상: {plan.files:,}개, {human_size(plan.bytes)}\n"
                "최근 파일과 쓰고 있는 파일은 건드리지 않아요. (지운 파일은 되돌릴 수 없어요)")

    def run(_args: dict) -> str:
        report = clean(roots(), get_min_age())
        if on_done:
            on_done(report)
        return report.summary(done=True)

    return Tool(
        name="cleanup_temp",
        description=("임시 파일(%TEMP%)을 정리해 디스크 공간을 비운다. 주인이 '임시 파일 정리해줘', '쓰레기 파일 청소해줘', "
                     "'메모리 정리해줘'(디스크 청소를 원하는 경우)라고 할 때 쓴다. 지운 파일은 되돌릴 수 없어서 허락을 받는다."),
        input_schema={"type": "object", "properties": {}},
        func=run, permission="approve", describe_action=describe,
    )


def make_memory_tool(read: Callable[[], MemoryStatus | None] = read_memory_status) -> Tool:
    def run(_args: dict) -> dict:
        status = read()
        if status is None:
            raise ToolError("메모리 정보를 읽지 못했어요.")
        return {
            "현황": status.summary(),
            "안내": ("RAM은 Windows가 자동으로 관리해서, 쓰지 않는 메모리를 억지로 비우면 효과가 잠깐이고 "
                   "오히려 느려질 수 있어요. 메모리가 부족하면 많이 쓰는 프로그램 중 안 쓰는 것을 끄는 게 가장 확실해요."),
        }

    return Tool(
        name="memory_status",
        description=("RAM 사용량과 메모리를 많이 쓰는 프로그램을 본다. '메모리 정리해줘'라고 하면: 이 도구로 현황을 보여 주고, "
                     "RAM은 Windows가 관리하므로 강제로 비우지 않는다고 짧게 설명한 뒤, 디스크 공간이 목적이면 cleanup_temp를 제안한다."),
        input_schema={"type": "object", "properties": {}},
        func=run, permission="free",
    )


# ── 자동 정리 ─────────────────────────────────────────────
@dataclass
class CleanupSettings:
    auto: bool = False
    every_days: int = 7
    min_age_days: int = DEFAULT_MIN_AGE_DAYS
    last_run: str = ""           # 마지막 정리 시각
    last_report: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict | None) -> CleanupSettings:
        data = data or {}
        return cls(
            auto=bool(data.get("auto", False)),
            every_days=max(1, int(data.get("every_days", 7))),
            min_age_days=max(1, int(data.get("min_age_days", DEFAULT_MIN_AGE_DAYS))),
            last_run=str(data.get("last_run", "")),
            last_report=dict(data.get("last_report") or {}),
        )

    def to_dict(self) -> dict:
        return asdict(self)

    def due(self, now: datetime) -> bool:
        if not self.auto:
            return False
        if not self.last_run:
            return True
        try:
            return now - datetime.fromisoformat(self.last_run) >= timedelta(days=self.every_days)
        except ValueError:
            return True


class AutoCleaner:
    """자동 정리: 때가 되면 배경 스레드에서 정리하고, 결과를 알림으로 남긴다."""

    def __init__(self, get_settings: Callable[[], CleanupSettings], save: Callable[[CleanupSettings], None],
                 roots: Callable[[], list[Path]] = temp_roots):
        self.get_settings = get_settings
        self.save = save
        self.roots = roots
        self._thread: threading.Thread | None = None

    def run_if_due(self, now: datetime | None = None, wait: bool = False) -> bool:
        now = now or datetime.now()
        settings = self.get_settings()
        if not settings.due(now) or (self._thread and self._thread.is_alive()):
            return False
        self._thread = threading.Thread(target=self._run, args=(settings, now), daemon=True)
        self._thread.start()
        if wait:
            self._thread.join()
        return True

    def _run(self, settings: CleanupSettings, now: datetime) -> None:
        try:
            report = clean(self.roots(), settings.min_age_days, now)
        except Exception:
            get_logger("cleanup").exception("자동 청소 실패")
            report = CleanupReport(finished_at=now.isoformat(timespec="seconds"))
        get_logger("cleanup").info("자동 청소: 파일 %d개, %s", report.files, human_size(report.bytes))
        settings.last_run = now.isoformat(timespec="seconds")
        settings.last_report = asdict(report)
        self.save(settings)


class CleanupReportTrigger:
    """자동 정리가 끝나면 한 번 알린다 (지운 게 있을 때만)."""

    def __init__(self, get_settings: Callable[[], CleanupSettings]):
        self.get_settings = get_settings

    def check(self, now: datetime) -> list[Notice]:
        s = self.get_settings()
        if not s.last_report:
            return []
        report = CleanupReport(**{k: v for k, v in s.last_report.items() if k in CleanupReport.__dataclass_fields__})
        if report.files == 0:
            return []
        return [Notice(id=f"cleanup:{report.finished_at}", text=f"자동 청소 끝! {report.summary(done=True)}",
                       emotion="happy", priority="info")]
