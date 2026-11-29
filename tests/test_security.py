"""보안 감시 테스트. Windows 기능(서명, 출처, 레지스트리)은 가짜로 바꿔 끼운다. 실제 악성코드는 쓰지 않음."""

import time
from datetime import datetime
from pathlib import Path

import pytest

from logic_core.security.assistant import (
    SecurityTrigger, make_defender_tool, make_quarantine_tool, make_security_report_tool, make_trust_tool,
    notice_for, run_defender_scan,
)
from logic_core.security.probes import Probes, Signature, WebOrigin
from logic_core.security.rules import (
    FileFacts, assess, command_target, double_extension, in_risky_place, is_candidate,
)
from logic_core.security.scanner import ScanLoop, SecurityScanner
from logic_core.tools import ToolError, ToolRegistry
from tests.fakes import offline_probes
from logic_core.triggers import NoticeManager

NOW = datetime(2026, 12, 1, 10, 0)


# ── 위험도 규칙 ───────────────────────────────────────────
def facts(name, **kw):
    return FileFacts(path=Path(f"C:/Users/me/Downloads/{name}"), **kw)


def test_signed_installer_from_internet_is_low():
    a = assess(facts("setup.exe", origin=WebOrigin(3, "https://example.com"), signature=Signature("Valid", "CN=Example")))
    assert a.level == "low"          # 정상 설치 파일로 매번 놀라게 하지 않음


def test_unsigned_download_is_medium():
    a = assess(facts("tool.exe", origin=WebOrigin(3, "https://x.example/tool.exe"), signature=Signature("NotSigned")))
    assert a.level == "medium"
    assert any("인터넷에서 받은" in r and "x.example" in r for r in a.reasons)


def test_double_extension_unsigned_is_high():
    a = assess(facts("견적서.pdf.exe", signature=Signature("NotSigned")))
    assert a.level == "high" and any("이중 확장자" in r for r in a.reasons)


def test_tampered_signature_is_high():
    a = assess(facts("app.exe", signature=Signature("HashMismatch")))
    assert a.score >= 5 and any("변조" in r for r in a.reasons)


def test_unsigned_autorun_in_appdata_is_high():
    f = FileFacts(path=Path("C:/Users/me/AppData/Roaming/upd/svc.exe"), signature=Signature("NotSigned"),
                  in_risky_place=True, is_autorun=True)
    a = assess(f)
    assert a.level == "high" and a.kind == "자동 실행 항목"


def test_new_shortcut_is_low():
    assert assess(facts("게임.lnk")).level == "low"   # 설치할 때 생기는 바로가기로 시끄럽지 않게


@pytest.mark.parametrize("name, decoy", [("a.pdf.exe", ".pdf"), ("사진.JPG.scr", ".jpg"), ("a.exe", None), ("v1.2.exe", None)])
def test_double_extension(name, decoy):
    assert double_extension(Path(name)) == decoy


def test_candidates_and_places():
    assert is_candidate(Path("x.EXE")) and is_candidate(Path("x.ps1")) and not is_candidate(Path("x.pdf"))
    assert in_risky_place(Path("C:/Users/me/AppData/Local/Temp/x.exe"))
    assert not in_risky_place(Path("C:/Users/me/Downloads/x.exe"))


@pytest.mark.parametrize("cmd, target", [
    ('"C:\\App Dir\\a.exe" --tray', "C:\\App Dir\\a.exe"),
    ("C:\\Program Files\\App\\a.exe -m", "C:\\Program Files\\App\\a.exe"),
    ("C:\\x\\run.bat", "C:\\x\\run.bat"),
])
def test_command_target(cmd, target):
    assert str(command_target(cmd)) == str(Path(target))


# ── 스캐너 ────────────────────────────────────────────────
class FakeSystem:
    def __init__(self):
        self.signatures: dict[str, Signature] = {}
        self.runs: dict[str, str] = {}

    def probes(self, startup: Path | None = None) -> Probes:
        return offline_probes(                          # 프로세스·예약 작업·서비스는 '없음' (실제 PC를 읽지 않게)
            signature=lambda p: self.signatures.get(p.name, Signature("NotSigned")),
            run_entries=lambda: dict(self.runs),
            startup_folders=lambda: [startup] if startup else [],
        )


@pytest.fixture
def env(tmp_path):
    watched = tmp_path / "Downloads"
    watched.mkdir()
    startup = tmp_path / "Startup"
    startup.mkdir()
    system = FakeSystem()
    scanner = SecurityScanner(tmp_path / "data", system.probes(startup))
    return scanner, watched, startup, system


def write(path: Path, data=b"MZ fake"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_disabled_by_default(env):
    scanner, watched, _, _ = env
    write(watched / "a.pdf.exe")
    assert scanner.scan(NOW) == [] and scanner.state.enabled is False


def test_existing_files_become_baseline_then_new_files_found(env):
    scanner, watched, _, _ = env
    write(watched / "old.pdf.exe")                       # 켜기 전부터 있던 파일
    scanner.enable([str(watched)])
    assert scanner.scan(NOW) == []                       # 첫 스캔은 기준선만
    write(watched / "견적서.pdf.exe")
    write(watched / "memo.txt", b"hello")                # 실행 파일이 아님 → 무시
    [f] = scanner.scan(NOW)
    assert f.name == "견적서.pdf.exe" and f.level == "high" and f.source == "folder"
    assert scanner.scan(NOW) == []                       # 같은 파일 반복 알림 없음


def test_modified_executable_is_rechecked(env):
    scanner, watched, _, _ = env
    exe = write(watched / "tool.exe")
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    time.sleep(0.01)
    write(exe, b"MZ changed content!")
    import os
    os.utime(exe, (time.time() + 5, time.time() + 5))
    found = scanner.scan(NOW)
    assert [f.name for f in found] == ["tool.exe"]       # 미서명 + 실행 파일 → 보통


def test_signed_file_not_reported(env):
    scanner, watched, _, system = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    system.signatures["setup.exe"] = Signature("Valid", "CN=Good Corp")
    write(watched / "setup.exe")
    assert scanner.scan(NOW) == []


def test_new_autorun_registry_entry(env, tmp_path):
    scanner, watched, _, system = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    payload = write(tmp_path / "AppData" / "Roaming" / "svc" / "svchost32.exe")
    system.runs["HKCU\\Run\\Updater"] = f'"{payload}" --silent'
    [f] = scanner.scan(NOW)
    assert f.source == "autorun" and f.level == "high" and f.autorun_key == "HKCU\\Run\\Updater"
    assert "자동 실행 등록 위치: HKCU\\Run\\Updater" in f.reasons[0]


def test_new_startup_folder_item(env):
    scanner, watched, startup, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    write(startup / "run.vbs", b"' script")
    [f] = scanner.scan(NOW)
    assert f.source == "autorun" and f.kind == "자동 실행 항목"


def test_quarantine_and_restore(env):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    bad = write(watched / "a.pdf.exe", b"MZ suspicious")
    [f] = scanner.scan(NOW)

    message = scanner.quarantine(f.id)
    assert not bad.exists() and "격리했어요" in message
    stored = list(scanner.quarantine_dir.glob("*.quarantined"))
    assert len(stored) == 1 and stored[0].read_bytes() == b"MZ suspicious"   # 지우지 않고 보관
    assert scanner.get(f.id).status == "quarantined"
    assert scanner.scan(NOW) == []                       # 격리 후 다시 알리지 않음

    scanner.restore(f.id)
    assert bad.read_bytes() == b"MZ suspicious"
    assert scanner.scan(NOW) == []                       # 복원한 파일은 신뢰 → 다시 안 알림


def test_restore_refuses_to_overwrite(env):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    write(watched / "a.pdf.exe")
    [f] = scanner.scan(NOW)
    scanner.quarantine(f.id)
    write(watched / "a.pdf.exe", b"new file with same name")
    with pytest.raises(ValueError, match="같은 이름"):
        scanner.restore(f.id)


def test_trust_by_hash_survives_rename(env):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    write(watched / "mytool.exe", b"MZ my own tool")
    [f] = scanner.scan(NOW)
    scanner.trust(f.id)
    write(watched / "copy" / "mytool_copy.exe", b"MZ my own tool")   # 같은 내용, 다른 이름
    assert scanner.scan(NOW) == []


def test_quarantine_missing_file(env):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    bad = write(watched / "a.pdf.exe")
    [f] = scanner.scan(NOW)
    bad.unlink()
    with pytest.raises(ValueError, match="이미 없어요"):
        scanner.quarantine(f.id)
    assert scanner.get(f.id).status == "gone"


def test_added_folder_existing_files_not_reported(env, tmp_path):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    other = tmp_path / "Other"
    write(other / "old.pdf.exe")
    scanner.set_folders([str(watched), str(other)])
    assert scanner.scan(NOW) == []


def test_state_persists(env, tmp_path):
    scanner, watched, _, system = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    write(watched / "a.pdf.exe")
    scanner.scan(NOW)
    again = SecurityScanner(tmp_path / "data", system.probes())
    assert again.state.enabled and len(again.findings()) == 1
    assert again.scan(NOW) == []


def test_depth_limit_and_skip_dirs(env):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    write(watched / "a" / "b" / "c" / "d" / "deep.pdf.exe")       # 너무 깊음
    write(watched / "node_modules" / "x.pdf.exe")                   # 건너뛰는 폴더
    assert scanner.scan(NOW) == []


def test_scan_loop_runs_in_background(env):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    loop = ScanLoop(scanner, interval_sec=60)
    loop.start()
    for _ in range(200):
        if scanner.state.initialized:
            break
        time.sleep(0.01)
    write(watched / "a.pdf.exe")
    loop.scan_now()
    for _ in range(300):
        if scanner.findings():
            break
        time.sleep(0.01)
    loop.stop()
    assert len(scanner.findings()) == 1


# ── 알림 ──────────────────────────────────────────────────
def found(env):
    scanner, watched, _, _ = env
    scanner.enable([str(watched)])
    scanner.scan(NOW)
    write(watched / "Downloads" / "견적서.pdf.exe")
    [f] = scanner.scan(NOW)
    return scanner, f


def test_notice_text_and_priority(env):
    _, f = found(env)
    n = notice_for(f)
    assert n.priority == "urgent" and n.emotion == "angry"
    assert "처음 보는 실행 파일이" in n.text and "견적서.pdf.exe" in n.text and "이중 확장자" in n.text
    assert "보안 확인해줘" in n.text


def test_trigger_once_per_finding_and_stops_after_action(env, tmp_path):
    scanner, f = found(env)
    m = NoticeManager([SecurityTrigger(scanner)], tmp_path / "n.json")
    m.set_do_not_disturb(True)                          # 긴급이라 방해 금지여도 알림
    assert len(m.poll(NOW)) == 1
    assert m.poll(NOW) == []


def test_trigger_ignores_handled(env):
    scanner, f = found(env)
    scanner.trust(f.id)
    assert SecurityTrigger(scanner).check(NOW) == []


# ── 도구 ──────────────────────────────────────────────────
def run_tool(tool, args, approve=True):
    reg = ToolRegistry()
    reg.register(tool)
    asked = []
    r = reg.execute(tool.name, args, lambda m: asked.append(m) or approve, lambda m: None)
    return r, asked


def test_report_tool(env):
    scanner, f = found(env)
    r, _ = run_tool(make_security_report_tool(scanner), {})
    assert f.id in r.content and "이중 확장자" in r.content and "백신을 대신하지 않는" in r.content


def test_report_tool_when_disabled(tmp_path):
    scanner = SecurityScanner(tmp_path / "data", FakeSystem().probes())
    r, _ = run_tool(make_security_report_tool(scanner), {})
    assert "꺼짐" in r.content


def test_quarantine_tool_needs_approval(env):
    scanner, f = found(env)
    tool = make_quarantine_tool(scanner)
    assert tool.permission == "approve"
    r, asked = run_tool(tool, {"finding_id": f.id}, approve=False)
    assert Path(f.path).exists() and "허락하지 않아서" in r.content
    assert f.name in asked[0] and "복원" in asked[0]
    run_tool(tool, {"finding_id": f.id}, approve=True)
    assert not Path(f.path).exists()


def test_trust_tool_needs_approval(env):
    scanner, f = found(env)
    tool = make_trust_tool(scanner)
    assert tool.permission == "approve"
    run_tool(tool, {"finding_id": f.id}, approve=True)
    assert scanner.get(f.id).status == "trusted"


def test_tool_with_unknown_id(env):
    scanner, _ = found(env)
    r, _ = run_tool(make_quarantine_tool(scanner), {"finding_id": "nope"})
    assert r.is_error


@pytest.mark.parametrize("code, word", [(0, "발견되지 않았어요"), (2, "위협을 발견"), (5, "코드 5")])
def test_defender_results(tmp_path, code, word):
    target = write(tmp_path / "x.exe")
    seen = []
    result = run_defender_scan(target, runner=lambda cmd: seen.append(cmd) or code)
    assert word in result
    assert seen[0][1:5] == ["-Scan", "-ScanType", "3", "-File"] and seen[0][5] == str(target)


def test_defender_missing_file(tmp_path):
    with pytest.raises(ToolError):
        run_defender_scan(tmp_path / "없음.exe", runner=lambda cmd: 0)


def test_defender_tool_is_notify(env):
    scanner, f = found(env)
    tool = make_defender_tool(scanner, runner=lambda cmd: 0)
    assert tool.permission == "notify"
    r, _ = run_tool(tool, {"finding_id": f.id})
    assert "발견되지 않았어요" in r.content


# ── 말로 보안 탭 열기 ─────────────────────────────────────
from desktop.ui_logic import TAB_SECURITY, settings_target  # noqa: E402


@pytest.mark.parametrize("text, tab", [
    ("보안 설정 열어줘", TAB_SECURITY), ("감시 폴더 바꿀래", TAB_SECURITY), ("보안 감시 켜줘", TAB_SECURITY),
    ("/security", TAB_SECURITY), ("보안 확인해줘", None), ("그 파일 왜 위험해?", None),
])
def test_security_intents(text, tab):
    assert settings_target(text) == tab
