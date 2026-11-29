"""시스템 감시 테스트: 예약 작업·서비스, 새로 실행된 프로그램, 쉬는 동안 CPU 과다 사용(채굴 의심), 프로그램 끄기."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from logic_core.security.assistant import make_terminate_tool, notice_for
from logic_core.security.probes import ProcInfo, Probes, Signature
from logic_core.security import scanner as scanner_mod
from logic_core.security.scanner import SecurityScanner, resolve_target
from logic_core.tools import ToolRegistry
from tests.fakes import offline_probes

T0 = datetime(2026, 12, 1, 14, 0)


class FakeSystem:
    def __init__(self):
        self.tasks: dict[str, str] | None = {}
        self.services: dict[str, str] | None = {}
        self.procs: list[ProcInfo] = []
        self.idle = 0.0
        self.signed: set[str] = set()
        self.killed: list[int] = []

    def probes(self) -> Probes:
        return offline_probes(
            signature=lambda p: Signature("Valid", "CN=Good") if p.name in self.signed else Signature("NotSigned"),
            scheduled_tasks=lambda: None if self.tasks is None else dict(self.tasks),
            services=lambda: None if self.services is None else dict(self.services),
            processes=lambda: list(self.procs),
            idle_seconds=lambda: self.idle,
            kill=self.killed.append,
            cpu_count=4,
        )


@pytest.fixture
def env(tmp_path, monkeypatch):
    # Windows에서는 tmp_path 자체가 ...\AppData\Local\Temp 아래라서 모든 파일이 '수상한 위치'로 보임.
    # 테스트 안의 가짜 경로(tmp_path 아래 부분)만 보고 판단하게 한다.
    real = scanner_mod.in_risky_place
    monkeypatch.setattr(scanner_mod, "in_risky_place",
                        lambda p: real(Path("C:/") / Path(p).relative_to(tmp_path))
                        if Path(p).is_relative_to(tmp_path) else real(p))
    system = FakeSystem()
    scanner = SecurityScanner(tmp_path / "data", system.probes())
    scanner.enable([])
    return scanner, system, tmp_path


def exe(tmp_path: Path, rel: str) -> Path:
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"MZ" + rel.encode())
    return p


# ── 예약 작업·서비스 ──────────────────────────────────────
def test_existing_tasks_are_baseline_new_task_found(env):
    scanner, system, tmp = env
    system.tasks = {"\\Microsoft\\Windows\\Defrag": '"C:\\Windows\\defrag.exe" -c'}
    assert scanner.scan(T0) == []                                     # 첫 확인: 기록만
    miner = exe(tmp, "AppData/Roaming/sysupd/xmr.exe")
    system.tasks["\\SystemUpdater"] = f'"{miner}" --background'
    scanner._scan_count = 10                                          # 다음이 무거운 확인 차례(10번에 한 번)
    [f] = scanner.scan(T0)
    assert f.source == "task" and f.kind == "예약 작업" and f.level == "high"
    assert "예약 작업 등록 위치: \\SystemUpdater" in f.reasons[0]


def test_new_service_found(env):
    scanner, system, tmp = env
    scanner.scan(T0)
    svc = exe(tmp, "ProgramData/svc/winsvc.exe")
    system.services["WinHelperSvc"] = f'"{svc}"'
    scanner._scan_count = 10
    [f] = scanner.scan(T0)
    assert f.source == "service" and f.kind == "서비스"
    n = notice_for(f)
    assert "서비스로 등록됐어요" in n.text


def test_heavy_checks_only_every_ten_scans(env):
    scanner, system, tmp = env
    scanner.scan(T0)
    system.services["New"] = f'"{exe(tmp, "AppData/x/new.exe")}"'
    assert scanner.scan(T0) == []                                     # 2번째: 아직
    scanner._scan_count = 10
    assert len(scanner.scan(T0)) == 1


def test_task_probe_failure_is_quiet(env):
    scanner, system, tmp = env
    system.tasks = None                                               # PowerShell 실패
    scanner.scan(T0)
    scanner._scan_count = 10
    assert scanner.scan(T0) == []


def test_upgrade_from_old_state_does_not_flood(tmp_path):
    """예전 버전(시스템 감시 없음)에서 넘어와도 기존 예약 작업이 한꺼번에 알림으로 쏟아지지 않음."""
    system = FakeSystem()
    system.tasks = {f"\\T{i}": f'"C:\\x{i}.exe"' for i in range(50)}
    scanner = SecurityScanner(tmp_path / "data", system.probes())
    scanner.enable([])
    scanner.state.initialized = True                                  # 예전 버전에서 이미 켜 둔 상태
    assert scanner.scan(T0) == []


def test_resolve_target_expands_env_and_path(monkeypatch, tmp_path):
    tool = exe(tmp_path, "bin/helper.exe")
    monkeypatch.setenv("MYAPP", str(tmp_path / "bin"))
    assert resolve_target("%MYAPP%/helper.exe /run") == tool or resolve_target("$MYAPP/helper.exe /run") == tool


# ── 새로 실행된 프로그램 ──────────────────────────────────
def test_new_process_checked_old_ones_not(env):
    scanner, system, tmp = env
    old = exe(tmp, "AppData/Local/old/old.exe")
    system.procs = [ProcInfo(100, "old", str(old), 1.0)]
    scanner.scan(T0)                                                  # 지금 돌던 것은 기록만
    new = exe(tmp, "AppData/Local/Temp/new.exe")
    system.procs.append(ProcInfo(200, "new", str(new), 1.0))
    [f] = scanner.scan(T0)
    assert f.source == "process" and f.pid == 200 and "지금 실행 중이에요" in f.reasons
    assert scanner.scan(T0) == []                                     # 같은 프로그램은 한 번만


def test_signed_new_process_is_quiet(env):
    scanner, system, tmp = env
    scanner.scan(T0)
    app = exe(tmp, "Programs/app.exe")
    system.signed.add("app.exe")
    system.procs = [ProcInfo(300, "app", str(app), 0.0)]
    assert scanner.scan(T0) == []


# ── 쉬는 동안 CPU 과다 사용 (채굴 의심) ───────────────────
def run_minutes(scanner, system, procs_by_minute, start=T0):
    found = []
    for minute, procs in enumerate(procs_by_minute):
        system.procs = procs
        found += [f for f in scanner.scan(start + timedelta(minutes=minute)) if f.source == "cpu"]
    return found


def heavy(path, minute, pid=500, cores_used=3.0):
    # 1분마다 CPU 시간이 cores_used × 60초씩 늘어남 → 4코어 중 3코어 = 75%
    return ProcInfo(pid, "xmrig", str(path), minute * 60 * cores_used)


def test_miner_detected_when_owner_away(env):
    scanner, system, tmp = env
    miner = exe(tmp, "Users/me/AppData/Roaming/svc/xmrig.exe")
    system.idle = 20 * 60                                             # 주인은 20분째 자리 비움
    system.procs = [heavy(miner, 0)]
    scanner.scan(T0 - timedelta(minutes=1))                           # 기준선
    found = run_minutes(scanner, system, [[heavy(miner, m)] for m in range(1, 14)])
    [f] = found
    assert f.level == "high" and f.pid == 500
    assert any("채굴" in r and "75%" in r for r in f.reasons)
    assert "CPU를 계속 많이 쓰고" in notice_for(f).text


def test_no_cpu_alert_while_owner_is_using_pc(env):
    scanner, system, tmp = env
    game = exe(tmp, "Games/game.exe")
    system.idle = 3.0                                                 # 주인이 게임 중
    scanner.scan(T0 - timedelta(minutes=1))
    assert run_minutes(scanner, system, [[heavy(game, m)] for m in range(15)]) == []


def test_no_cpu_alert_for_signed_normal_program(env):
    scanner, system, tmp = env
    encoder = exe(tmp, "Programs/encoder.exe")
    system.signed.add("encoder.exe")
    system.idle = 30 * 60
    scanner.scan(T0 - timedelta(minutes=1))
    assert run_minutes(scanner, system, [[heavy(encoder, m)] for m in range(15)]) == []


def test_short_spike_is_not_alerted(env):
    scanner, system, tmp = env
    p = exe(tmp, "AppData/Local/x/spike.exe")
    system.idle = 30 * 60
    scanner.scan(T0 - timedelta(minutes=1))
    minutes = [[heavy(p, m)] for m in range(5)] + [[ProcInfo(500, "x", str(p), 5 * 180)]] * 10   # 5분만 바쁨
    assert run_minutes(scanner, system, minutes) == []


def test_cpu_unknown_idle_disables_detection(env):
    scanner, system, tmp = env
    p = exe(tmp, "AppData/Local/x/m.exe")
    scanner.probes.idle_seconds = lambda: None
    scanner.scan(T0 - timedelta(minutes=1))
    assert run_minutes(scanner, system, [[heavy(p, m)] for m in range(15)]) == []


# ── 프로그램 끄기 ─────────────────────────────────────────
def found_process(env):
    scanner, system, tmp = env
    scanner.scan(T0)
    bad = exe(tmp, "AppData/Local/Temp/bad.exe")
    system.procs = [ProcInfo(777, "bad", str(bad), 1.0)]
    [f] = scanner.scan(T0)
    return scanner, system, f


def test_terminate_kills_matching_process(env):
    scanner, system, f = found_process(env)
    message = scanner.terminate(f.id)
    assert system.killed == [777] and "격리" in message
    assert scanner.get(f.id).status == "stopped"


def test_terminate_refuses_if_pid_reused(env):
    scanner, system, f = found_process(env)
    system.procs = [ProcInfo(777, "notepad", "C:\\Windows\\notepad.exe", 0.0)]   # 같은 번호, 다른 프로그램
    with pytest.raises(ValueError, match="이미 꺼져"):
        scanner.terminate(f.id)
    assert system.killed == []


def test_terminate_tool_needs_approval(env):
    scanner, system, f = found_process(env)
    tool = make_terminate_tool(scanner)
    assert tool.permission == "approve"
    reg = ToolRegistry()
    reg.register(tool)
    asked = []
    reg.execute(tool.name, {"finding_id": f.id}, lambda m: asked.append(m) or False, lambda m: None)
    assert system.killed == [] and "777" in asked[0]


def test_stopped_finding_can_still_be_quarantined(env):
    scanner, system, f = found_process(env)
    scanner.terminate(f.id)
    system.procs = []
    scanner.quarantine(f.id)
    assert not Path(f.path).exists()
