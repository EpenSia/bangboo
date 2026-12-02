"""보안 감시 스캐너: 새로 생긴 실행 파일·자동 실행 항목을 찾아 위험도를 매긴다.

- 감시는 주인이 켜고 폴더를 고른다 (기본 꺼짐).
- 처음 켤 때 있던 것은 '기준선'으로 기록만 하고 알리지 않는다. 그 뒤 새로 생기거나 바뀐 것만 본다.
- 파일 내용은 읽지 않는다. (해시 계산, 격리할 때 옮기기만)
- 위험도가 '보통' 이상이면 발견 기록(Finding)으로 남기고, 알림 트리거가 이것을 가져간다.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import uuid
from dataclasses import asdict, dataclass, field
import shutil as _shutil
from datetime import datetime, timedelta
from pathlib import Path

from logic_core.logs import get_logger
from logic_core.security.probes import ProcInfo, Probes, default_watch_folders
from logic_core.security.behavior import IocStore, chain_risk, is_public_ip
from logic_core.security.rules import (
    Assessment, FileFacts, assess, command_target, in_risky_place, is_candidate,
)

MAX_DEPTH = 3            # 감시 폴더 안쪽으로 몇 단계까지 볼지
MAX_FILES = 20_000       # 한 번에 훑는 최대 파일 수 (거대한 폴더 보호)
MAX_FINDINGS = 100
SYSTEM_EVERY = 10        # 예약 작업·서비스는 무거워서 10번에 한 번 (약 10분)
MAX_SEEN_PROCESSES = 3000
CPU_HEAVY_PERCENT = 40   # 전체 CPU의 이만큼 이상을
CPU_HEAVY_MINUTES = 10   # 이만큼 계속 쓰면
CPU_IDLE_MINUTES = 5     # (주인이 이만큼 이상 손을 뗀 상태일 때만)
GPU_HEAVY_PERCENT = 50   # 그래픽카드를 이만큼 이상 (채굴은 보통 90% 넘게)
GPU_HEAVY_MINUTES = 10
NET_EVERY = 5            # 인터넷 연결 확인은 5번에 한 번 (약 5분)
MAX_NET_CHECKED = 2000
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "$recycle.bin"}


@dataclass
class Finding:
    id: str
    found_at: str
    path: str
    kind: str
    level: str               # high / medium
    score: int
    reasons: list[str]
    source: str              # folder / autorun / task / service / process / cpu / gpu / chain / network / ioc
    sha256: str | None = None
    status: str = "new"      # new / stopped / quarantined / trusted / gone
    autorun_key: str | None = None
    pid: int | None = None   # 실행 중인 프로그램이면 프로세스 번호

    @property
    def name(self) -> str:
        return Path(self.path).name


@dataclass
class SecurityState:
    enabled: bool = False
    folders: list[str] = field(default_factory=list)
    watch_autoruns: bool = True
    initialized: bool = False                              # 기준선을 만들었는지
    baseline: dict[str, list] = field(default_factory=dict)   # 경로 → [크기, 수정시각]
    autoruns: dict[str, str] = field(default_factory=dict)    # 자동 실행 항목 기준선
    trusted: list[str] = field(default_factory=list)          # 신뢰한 파일 sha256
    findings: list[dict] = field(default_factory=list)
    # 시스템 감시 (예약 작업·서비스·실행 중 프로그램·CPU). None = 아직 기준선 없음 → 첫 확인 때 기록만
    watch_system: bool = True
    tasks: dict[str, str] | None = None
    services: dict[str, str] | None = None
    seen_processes: list[str] | None = None                   # 실행된 적 있는 프로그램 경로 (소문자)
    net_checked: list[str] = field(default_factory=list)      # 인터넷 연결을 이미 확인한 프로그램 경로 (소문자)


def resolve_target(command: str) -> Path | None:
    """등록된 명령에서 실제 실행 파일을 찾는다. %windir% 같은 환경 변수와 'rundll32.exe'처럼 경로 없는 이름도 풀어 줌."""
    target = command_target(os.path.expandvars(command))
    if target is None:
        return None
    if not target.is_absolute():
        found = _shutil.which(str(target))
        if found:
            return Path(found)
    return target


def sha256_of(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


class SecurityScanner:
    def __init__(self, data_dir: str | Path = "data", probes: Probes | None = None,
                 own_paths: list[Path] | None = None):
        self.data_dir = Path(data_dir)
        # 방부 자신의 파일 (서명 없는 Bangboo.exe를 스스로 의심하지 않도록)
        self.own_paths = [p.resolve() for p in (own_paths or [])]
        self.path = self.data_dir / "security.json"
        self.quarantine_dir = self.data_dir / "quarantine"
        self.probes = probes or Probes()
        self.lock = threading.RLock()          # 배경 스캔과 화면(설정 탭·도구)이 함께 쓰므로
        self.state = self._load()
        self._scan_count = 0
        self._cpu_samples: dict[int, tuple[float, datetime]] = {}
        self._cpu_heavy_since: dict[int, tuple[datetime, list[float]]] = {}
        self._cpu_reported: set[tuple[int, str]] = set()
        self._gpu_heavy_since: dict[int, tuple[datetime, list[float]]] = {}
        self._gpu_reported: set[tuple[int, str]] = set()
        self._known_pids: set[int] | None = None               # '무엇이 실행했나' 확인용 (첫 확인은 기록만)
        self._ioc_reported: set[tuple[str, str]] = set()
        self.ioc = IocStore(self.data_dir / "ioc")             # 알려진 악성 해시·IP·도메인 목록

    # ── 설정 ──────────────────────────────────────────────
    def enable(self, folders: list[str] | None = None, watch_autoruns: bool = True) -> None:
        with self.lock:
            self.state.enabled = True
            self.state.folders = folders if folders is not None else [str(p) for p in default_watch_folders()]
            self.state.watch_autoruns = watch_autoruns
            self.state.initialized = False      # 켤 때마다 기준선을 새로 만듦
            self._save()

    def disable(self) -> None:
        with self.lock:
            self.state.enabled = False
            self._save()

    def set_folders(self, folders: list[str]) -> None:
        with self.lock:
            added = set(folders) - set(self.state.folders)
            self.state.folders = folders
            if added:   # 새로 추가한 폴더의 기존 파일은 알리지 않도록 기준선에만 넣음
                for path, stamp in self._scan_folders([Path(f) for f in added]).items():
                    self.state.baseline[path] = stamp
            self._save()

    # ── 스캔 ──────────────────────────────────────────────
    def scan(self, now: datetime | None = None) -> list[Finding]:
        """한 번 훑어서 새 발견을 돌려준다. 꺼져 있으면 아무것도 안 함.

        서명 확인·PowerShell은 몇 초 걸릴 수 있어서, 잠금은 '읽기'와 '기록' 때만 잡는다. (화면이 멈추지 않게)"""
        now = now or datetime.now()
        with self.lock:
            if not self.state.enabled:
                return []
            folders = [Path(f) for f in self.state.folders]
            watch_autoruns, watch_system = self.state.watch_autoruns, self.state.watch_system
            initialized = self.state.initialized
            baseline, autorun_base = dict(self.state.baseline), dict(self.state.autoruns)
            task_base = None if self.state.tasks is None else dict(self.state.tasks)
            service_base = None if self.state.services is None else dict(self.state.services)
            seen = None if self.state.seen_processes is None else set(self.state.seen_processes)
            trusted = set(self.state.trusted)
        self._scan_count += 1
        self.ioc.refresh()

        current = self._scan_folders(folders)
        autoruns = self._read_autoruns() if watch_autoruns else {}
        found: list[Finding] = []
        if initialized:
            for path, stamp in current.items():
                if baseline.get(path) != stamp:
                    finding = self._check_file(Path(path), now, "folder", trusted)
                    if finding:
                        found.append(finding)
            for key, command in autoruns.items():
                if autorun_base.get(key) != command:
                    finding = self._check_autorun(key, command, now, trusted)
                    if finding:
                        found.append(finding)

        # ── 시스템 감시 ──
        tasks = services = None
        if watch_system:
            heavy = task_base is None or service_base is None or self._scan_count % SYSTEM_EVERY == 1
            if heavy:
                tasks, services = self.probes.scheduled_tasks(), self.probes.services()
                for current_map, base, kind, source in ((tasks, task_base, "예약 작업", "task"),
                                                        (services, service_base, "서비스", "service")):
                    if current_map is None or base is None:
                        continue   # 확인 실패 또는 첫 기준선
                    for key, command in current_map.items():
                        if base.get(key) != command:
                            finding = self._check_autorun(key, command, now, trusted, kind=kind, source=source)
                            if finding:
                                found.append(finding)
            procs = self.probes.processes()
            if procs is not None:
                chained = self._check_chains(procs, now, trusted)
                found += chained
                seen, more = self._check_processes(procs, seen, now, trusted, skip={f.path.lower() for f in chained})
                found += more
                found += self._check_cpu(procs, now, trusted)
                found += self._check_gpu(procs, now, trusted)
                if self._scan_count % NET_EVERY == 1:
                    with self.lock:
                        net_checked = set(self.state.net_checked)
                    more, net_checked = self._check_network(procs, now, trusted, net_checked)
                    found += more
                    with self.lock:
                        self.state.net_checked = sorted(net_checked)[-MAX_NET_CHECKED:]

        with self.lock:
            if not self.state.enabled:   # 스캔하는 동안 꺼졌으면 버림
                return []
            self.state.baseline, self.state.autoruns = current, autoruns
            self.state.initialized = True   # 첫 스캔은 기준선만 기록하고 알리지 않음
            if tasks is not None:
                self.state.tasks = tasks
            if services is not None:
                self.state.services = services
            if seen is not None:
                self.state.seen_processes = sorted(seen)[-MAX_SEEN_PROCESSES:]
            self.state.findings += [asdict(f) for f in found]
            self.state.findings = self.state.findings[-MAX_FINDINGS:]
            self._save()
        return found

    # ── 실행 중인 프로그램 ────────────────────────────────
    def _check_processes(self, procs: list[ProcInfo], seen: set[str] | None, now: datetime,
                         trusted: set[str], skip: set[str] = frozenset()) -> tuple[set[str], list[Finding]]:
        """처음 보는 실행 파일이 실행되면 검사한다. 첫 확인 때는 지금 실행 중인 것을 기록만."""
        first = seen is None
        seen = set() if seen is None else seen
        found = []
        for proc in procs:
            if not proc.path or proc.pid == os.getpid():
                continue
            key = proc.path.lower()
            if key in seen:
                continue
            seen.add(key)
            if first or key in skip:
                continue
            finding = self._check_file(Path(proc.path), now, "process", trusted, running=True, pid=proc.pid)
            if finding:
                found.append(finding)
        return seen, found

    def _check_cpu(self, procs: list[ProcInfo], now: datetime, trusted: set[str]) -> list[Finding]:
        """주인이 PC를 쉬는 동안 CPU를 오래 많이 쓰는 프로그램 (채굴 프로그램의 대표적인 흔적)."""
        idle = self.probes.idle_seconds()
        previous, self._cpu_samples = self._cpu_samples, {p.pid: (p.cpu_seconds, now) for p in procs}
        if idle is None or idle < CPU_IDLE_MINUTES * 60:
            self._cpu_heavy_since.clear()   # 주인이 쓰는 중이면 게임·작업일 수 있으니 세지 않음
            return []
        found = []
        cores = max(1, self.probes.cpu_count)
        alive = set()
        for p in procs:
            alive.add(p.pid)
            before = previous.get(p.pid)
            if before is None or not p.path or p.pid == os.getpid():
                continue
            seconds = (now - before[1]).total_seconds()
            if seconds <= 0:
                continue
            percent = (p.cpu_seconds - before[0]) / (seconds * cores) * 100
            if percent < CPU_HEAVY_PERCENT:
                self._cpu_heavy_since.pop(p.pid, None)
                continue
            since, total = self._cpu_heavy_since.get(p.pid, (before[1], []))
            total = total + [percent]
            self._cpu_heavy_since[p.pid] = (since, total)
            key = (p.pid, p.path.lower())
            if now - since >= timedelta(minutes=CPU_HEAVY_MINUTES) and key not in self._cpu_reported:
                self._cpu_reported.add(key)
                average = sum(total) / len(total)
                finding = self._check_file(Path(p.path), now, "cpu", trusted, running=True, pid=p.pid,
                                           cpu_percent=average, require_suspicious=True)
                if finding:
                    found.append(finding)
        for pid in list(self._cpu_heavy_since):
            if pid not in alive:
                del self._cpu_heavy_since[pid]
        return found

    # ── 무엇이 무엇을 실행했나 ──────────────────────────────
    def _check_chains(self, procs: list[ProcInfo], now: datetime, trusted: set[str]) -> list[Finding]:
        """새로 실행된 프로그램마다 '누가 실행했는지' 확인 (문서 프로그램·런처 → 명령 도구 등).
        1분마다 보는 거라 아주 짧게 실행되고 끝난 건 놓칠 수 있다."""
        by_pid = {p.pid: p for p in procs}
        first = self._known_pids is None
        known = self._known_pids or set()
        self._known_pids = set(by_pid)
        if first:
            return []
        found = []
        for p in procs:
            if p.pid in known or p.pid == os.getpid():
                continue
            risk = chain_risk(p, by_pid.get(p.parent_pid) if p.parent_pid else None)
            if risk is None:
                continue
            path = Path(p.path) if p.path else Path(p.name + ".exe")
            finding = self._check_file(path, now, "chain", trusted, running=True, pid=p.pid,
                                       chain_score=risk.score, chain_reasons=risk.reasons)
            if finding:
                found.append(finding)
        return found

    # ── 그래픽카드 채굴 ──────────────────────────────────────
    def _check_gpu(self, procs: list[ProcInfo], now: datetime, trusted: set[str]) -> list[Finding]:
        """주인이 쉬는 동안 GPU를 오래 많이 쓰는 프로그램. 주인이 PC를 쓰는 중엔 GPU를 확인하지도 않음 (가볍게)."""
        idle = self.probes.idle_seconds()
        if idle is None or idle < CPU_IDLE_MINUTES * 60:
            self._gpu_heavy_since.clear()
            return []
        usage = self.probes.gpu_usage()
        if not usage:
            self._gpu_heavy_since.clear()
            return []
        by_pid = {p.pid: p for p in procs}
        found = []
        for pid in list(self._gpu_heavy_since):
            if usage.get(pid, 0) < GPU_HEAVY_PERCENT:
                del self._gpu_heavy_since[pid]
        for pid, percent in usage.items():
            p = by_pid.get(pid)
            if percent < GPU_HEAVY_PERCENT or p is None or not p.path or pid == os.getpid():
                continue
            since, values = self._gpu_heavy_since.get(pid, (now, []))
            values = values + [percent]
            self._gpu_heavy_since[pid] = (since, values)
            key = (pid, p.path.lower())
            if now - since >= timedelta(minutes=GPU_HEAVY_MINUTES) and key not in self._gpu_reported:
                self._gpu_reported.add(key)
                finding = self._check_file(Path(p.path), now, "gpu", trusted, running=True, pid=pid,
                                           gpu_percent=sum(values) / len(values), require_suspicious=True)
                if finding:
                    found.append(finding)
        return found

    # ── 인터넷 연결 ─────────────────────────────────────────
    def _check_network(self, procs: list[ProcInfo], now: datetime, trusted: set[str],
                       checked: set[str]) -> tuple[list[Finding], set[str]]:
        """(1) 알려진 악성 IP·도메인(IoC)에 연결된 프로그램 → 서명이 있어도 알림
        (2) AppData·Temp 같은 곳의 서명 없는 프로그램이 인터넷에 연결 → 프로그램마다 한 번 확인"""
        conns = self.probes.connections()
        if not conns:
            return [], checked
        by_pid = {p.pid: p for p in procs}
        dns = (self.probes.dns_cache() or {}) if self.ioc.domains else {}
        found, done_now = [], set()
        for c in conns:
            if not is_public_ip(c.remote_ip):
                continue
            p = by_pid.get(c.pid)
            if p is None or p.pid == os.getpid():
                continue
            path = Path(p.path) if p.path else Path(p.name + ".exe")
            key = str(path).lower()
            where = f"{c.remote_ip}:{c.remote_port}"
            hit = None
            if self.ioc.match_ip(c.remote_ip):
                hit = f"악성 서버 IP {c.remote_ip}"
            else:
                for name in sorted(dns.get(c.remote_ip, ())):
                    bad = self.ioc.match_domain(name)
                    if bad:
                        hit, where = f"악성 도메인 {bad}", f"{name} ({c.remote_ip}:{c.remote_port})"
                        break
            if hit:
                if (key, hit) in self._ioc_reported:
                    continue
                self._ioc_reported.add((key, hit))
                finding = self._check_file(path, now, "ioc", trusted, running=True, pid=p.pid, ioc=hit, network=where)
                if finding:
                    found.append(finding)
                continue
            if key in checked or key in done_now or not p.path or not in_risky_place(path):
                continue
            done_now.add(key)
            finding = self._check_file(path, now, "network", trusted, running=True, pid=p.pid, network=where,
                                       require_unsigned=True)
            if finding:
                found.append(finding)
        return found, checked | done_now

    def _scan_folders(self, folders: list[Path]) -> dict[str, list]:
        result: dict[str, list] = {}
        count = 0
        for root in folders:
            if not root.is_dir():
                continue
            base_depth = len(root.parts)
            for dirpath, dirnames, filenames in os.walk(root):
                depth = len(Path(dirpath).parts) - base_depth
                dirnames[:] = [] if depth >= MAX_DEPTH else [d for d in dirnames if d.lower() not in SKIP_DIRS]
                for name in filenames:
                    count += 1
                    if count > MAX_FILES:
                        return result
                    p = Path(dirpath) / name
                    if not is_candidate(p):
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    result[str(p)] = [st.st_size, int(st.st_mtime)]
        return result

    def _read_autoruns(self) -> dict[str, str]:
        entries = dict(self.probes.run_entries())
        for folder in self.probes.startup_folders():
            if folder.is_dir():
                for p in folder.iterdir():
                    if p.is_file() and p.name.lower() != "desktop.ini":
                        entries[f"Startup\\{p.name}"] = str(p)
        return entries

    def _facts(self, path: Path, autorun: bool = False, **extra) -> FileFacts:
        exists = path.is_file()
        return FileFacts(
            path=path,
            origin=self.probes.web_origin(path) if exists else None,
            signature=self.probes.signature(path) if exists else None,
            hidden=self.probes.hidden(path) if exists else False,
            in_risky_place=in_risky_place(path),
            is_autorun=autorun,
            **extra,
        )

    def _make_finding(self, path: Path, a: Assessment, now: datetime, source: str, sha: str | None,
                      autorun_key: str | None = None, pid: int | None = None) -> Finding:
        return Finding(
            id=uuid.uuid4().hex[:8], found_at=now.isoformat(timespec="seconds"), path=str(path),
            kind=a.kind, level=a.level, score=a.score, reasons=a.reasons, source=source, sha256=sha,
            autorun_key=autorun_key, pid=pid,
        )

    def _is_own(self, path: Path) -> bool:
        try:
            resolved = path.resolve()
        except OSError:
            return False
        return any(resolved == own or own in resolved.parents for own in self.own_paths)

    def _check_file(self, path: Path, now: datetime, source: str, trusted: set[str], running: bool = False,
                    pid: int | None = None, require_suspicious: bool = False, require_unsigned: bool = False,
                    **extra) -> Finding | None:
        """extra: FileFacts의 추가 정보 (cpu_percent, gpu_percent, chain_score/chain_reasons, network, ioc)."""
        if self._is_own(path):
            return None
        sha = sha256_of(path)
        if sha and sha in trusted:
            return None
        if self.ioc.match_hash(sha) and not extra.get("ioc"):
            extra["ioc"] = f"악성 파일 해시 {sha[:16]}…"
            source = "ioc"
        facts = self._facts(path, running=running, **extra)
        if require_unsigned and facts.signature is not None and facts.signature.status == "Valid" and not facts.ioc:
            return None
        if require_suspicious and not facts.ioc:
            # CPU를 많이 쓴다는 것만으로는 알리지 않음 (정상 서명된 게임·인코더 등). 서명 없거나 수상한 위치일 때만
            sig_ok = facts.signature is not None and facts.signature.status == "Valid"
            if sig_ok and not facts.in_risky_place:
                return None
        a = assess(facts)
        if a.level == "low":
            return None
        return self._make_finding(path, a, now, source, sha, pid=pid)

    def _check_autorun(self, key: str, command: str, now: datetime, trusted: set[str],
                       kind: str = "자동 실행 항목", source: str = "autorun") -> Finding | None:
        target = resolve_target(command)
        if target is None or self._is_own(target):
            return None
        sha = sha256_of(target) if target.is_file() else None
        if sha and sha in trusted:
            return None
        a = assess(self._facts(target, autorun=True, autorun_kind=kind))
        label = "자동 실행" if kind == "자동 실행 항목" else kind
        a.reasons.insert(0, f"{label} 등록 위치: {key}")
        if a.level == "low":
            return None
        return self._make_finding(target, a, now, source, sha, autorun_key=key)

    # ── 발견 목록 / 조치 ──────────────────────────────────
    def findings(self, include_closed: bool = True) -> list[Finding]:
        with self.lock:
            items = [Finding(**d) for d in self.state.findings]
        return items if include_closed else [f for f in items if f.status == "new"]

    def get(self, finding_id: str) -> Finding | None:
        return next((f for f in self.findings() if f.id == finding_id), None)

    def _update(self, finding_id: str, **changes) -> None:
        for d in self.state.findings:
            if d["id"] == finding_id:
                d.update(changes)

    def quarantine(self, finding_id: str) -> str:
        """파일을 격리 폴더로 옮기고 이름 끝에 .quarantined를 붙여 실행되지 않게 한다. 지우지 않음 → 복원 가능."""
        with self.lock:
            f = self.get(finding_id)
            if f is None:
                raise ValueError("그런 발견 기록이 없어요.")
            src = Path(f.path)
            if not src.is_file():
                self._update(finding_id, status="gone")
                self._save()
                raise ValueError("파일이 이미 없어요. (지워졌거나 옮겨졌어요)")
            self.quarantine_dir.mkdir(parents=True, exist_ok=True)
            dest = self.quarantine_dir / f"{f.id}_{src.name}.quarantined"
            shutil.move(str(src), str(dest))
            meta = {"id": f.id, "original": str(src), "stored": str(dest), "sha256": f.sha256,
                    "quarantined_at": datetime.now().isoformat(timespec="seconds")}
            (self.quarantine_dir / f"{f.id}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                                              encoding="utf-8")
            self.state.baseline.pop(str(src), None)
            self._update(finding_id, status="quarantined")
            self._save()
            note = " 자동 실행 등록은 남아 있지만 실행할 파일이 없어져서 동작하지 않아요." if f.autorun_key else ""
            return f"'{src.name}'을(를) 격리했어요.{note} 필요하면 보안 탭에서 복원할 수 있어요."

    def restore(self, finding_id: str) -> str:
        with self.lock:
            meta_path = self.quarantine_dir / f"{finding_id}.json"
            if not meta_path.exists():
                raise ValueError("격리 기록을 찾을 수 없어요.")
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            original, stored = Path(meta["original"]), Path(meta["stored"])
            if original.exists():
                raise ValueError("원래 위치에 같은 이름의 파일이 있어서 복원하지 않았어요.")
            original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stored), str(original))
            meta_path.unlink()
            if meta.get("sha256"):
                self.state.trusted.append(meta["sha256"])   # 직접 복원한 파일은 다시 알리지 않음
            st = original.stat()
            self.state.baseline[str(original)] = [st.st_size, int(st.st_mtime)]
            self._update(finding_id, status="trusted")
            self._save()
            return f"'{original.name}'을(를) 원래 위치로 복원했어요."

    def trust(self, finding_id: str) -> str:
        with self.lock:
            f = self.get(finding_id)
            if f is None:
                raise ValueError("그런 발견 기록이 없어요.")
            if f.sha256 and f.sha256 not in self.state.trusted:
                self.state.trusted.append(f.sha256)
            self._update(finding_id, status="trusted")
            self._save()
            return f"'{f.name}'을(를) 믿을 수 있는 파일로 기록했어요. 같은 파일은 다시 알리지 않을게요."

    def terminate(self, finding_id: str) -> str:
        """실행 중인 의심 프로그램을 끈다. 프로세스 번호가 재사용됐을 수 있어서, 같은 파일인지 확인한 뒤에만."""
        with self.lock:
            f = self.get(finding_id)
        if f is None:
            raise ValueError("그런 발견 기록이 없어요.")
        if f.pid is None:
            raise ValueError("실행 중인 프로그램으로 발견된 항목이 아니에요.")
        procs = self.probes.processes() or []
        match = next((p for p in procs if p.pid == f.pid and (p.path or "").lower() == f.path.lower()), None)
        if match is None:
            raise ValueError("그 프로그램은 이미 꺼져 있어요.")
        self.probes.kill(f.pid)
        with self.lock:
            self._update(finding_id, status="stopped")
            self._save()
        return (f"'{f.name}'을(를) 껐어요. 다시 켜지지 않게 하려면 이어서 '격리'해 주세요."
                + (" 자동 실행 등록도 확인이 필요해요." if f.source in ("task", "service", "autorun") else ""))

    def quarantined(self) -> list[dict]:
        if not self.quarantine_dir.is_dir():
            return []
        items = []
        for p in sorted(self.quarantine_dir.glob("*.json")):
            try:
                items.append(json.loads(p.read_text(encoding="utf-8")))
            except (ValueError, OSError):
                continue
        return items

    # ── 저장 ──────────────────────────────────────────────
    def _load(self) -> SecurityState:
        if not self.path.exists():
            return SecurityState()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return SecurityState(**{k: v for k, v in data.items() if k in SecurityState.__dataclass_fields__})
        except (ValueError, TypeError):
            return SecurityState()

    def _save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self.state), ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)


class ScanLoop:
    """배경 스레드에서 주기적으로 스캔한다 (화면이 멈추지 않게)."""

    def __init__(self, scanner: SecurityScanner, interval_sec: int = 60):
        self.scanner = scanner
        self.interval = interval_sec
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            if not self._stop.is_set():
                return                      # 이미 돌고 있음
            self._thread.join(timeout=5)    # 방금 끈 스레드가 끝나기를 기다렸다가 새로 시작
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="bangboo-security")
        self._thread.start()

    def scan_now(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.scanner.scan()
            except Exception:
                get_logger("security").exception("보안 검사 실패")   # 한 번 실패해도 감시는 계속
            self._wake.wait(self.interval)
            self._wake.clear()
