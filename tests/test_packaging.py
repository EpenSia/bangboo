""".exe 배포 준비 테스트: 폴더 위치, 버전 비교, 새 버전 알림, 보안 감시의 자기 자신 제외."""

import time
from datetime import date, datetime
from pathlib import Path

from logic_core import paths
from logic_core.security.probes import ProcInfo
from logic_core.security.scanner import SecurityScanner
from logic_core.updates import Release, UpdateChecker, UpdateTrigger, is_newer, parse_version
from logic_core.version import __version__
from tests.test_security_system import FakeSystem, T0, exe

NOW = datetime(2026, 12, 1, 10, 0)


# ── 폴더 위치 ──────────────────────────────────────
def test_dev_mode_uses_project_folder(monkeypatch):
    monkeypatch.delattr("sys.frozen", raising=False)
    assert not paths.is_frozen()
    assert paths.resource_dir() == paths.user_dir() == paths.project_dir()
    assert paths.resource("assets", "character").is_dir()
    assert paths.resource("config", "settings.example.json").is_file()


def test_frozen_mode_splits_resource_and_user(monkeypatch, tmp_path):
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys._MEIPASS", str(tmp_path / "bundle"), raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert paths.resource_dir() == tmp_path / "bundle"
    assert paths.user_dir() == tmp_path / "local" / "BangbooButler"


def test_prepare_user_dir_copies_example_once(monkeypatch, tmp_path):
    monkeypatch.delattr("sys.frozen", raising=False)
    target = paths.prepare_user_dir(tmp_path / "u")
    settings = target / "config" / "settings.json"
    assert (target / "data").is_dir() and settings.is_file()
    settings.write_text('{"mine": true}', encoding="utf-8")
    paths.prepare_user_dir(target)                                  # 두 번째: 덮어쓰지 않음
    assert settings.read_text(encoding="utf-8") == '{"mine": true}'


def test_example_settings_is_valid_json():
    import json
    json.loads(paths.resource("config", "settings.example.json").read_text(encoding="utf-8"))


def test_icon_has_windows_sizes():
    data = paths.resource("assets", "bangboo.ico").read_bytes()
    assert data[:4] == b"\x00\x00\x01\x00"                          # ICO 머리
    count = int.from_bytes(data[4:6], "little")
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}
    assert {16, 32, 48, 256} <= sizes


# ── 버전 비교 ──────────────────────────────────────
def test_parse_version():
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("0.2.0-beta") == (0, 2, 0)
    assert parse_version("latest") is None


def test_is_newer():
    assert is_newer("v0.1.1", "0.1.0")
    assert is_newer("1.0", "0.9.9")
    assert not is_newer("0.1", "0.1.0")                             # 자릿수만 다르면 같은 버전
    assert not is_newer("v0.0.9", "0.1.0")
    assert not is_newer("nightly", "0.1.0")


# ── 새 버전 알림 ──────────────────────────────────────
def wait_checked(checker: UpdateChecker):
    for _ in range(100):
        if checker.checked_on is not None:
            return
        time.sleep(0.01)


def test_update_notice_once_per_version():
    calls = []
    checker = UpdateChecker(lambda: calls.append(1) or Release("v9.0.0", "https://example/rel"))
    trig = UpdateTrigger(checker, current="0.1.0")
    trig.check(NOW)                                                 # 첫 호출: 배경에서 확인 시작
    wait_checked(checker)
    [n] = trig.check(NOW)
    assert n.id == "update:v9.0.0" and "https://example/rel" in n.text
    trig.check(NOW)
    assert len(calls) == 1                                          # 같은 날엔 다시 묻지 않음


def test_no_notice_when_up_to_date_or_disabled_or_offline():
    same = UpdateChecker(lambda: Release(f"v{__version__}", "u"))
    same.get(NOW.date()); wait_checked(same)
    assert UpdateTrigger(same).check(NOW) == []

    newer = UpdateChecker(lambda: Release("v99.0", "u"))
    newer.get(NOW.date()); wait_checked(newer)
    assert UpdateTrigger(newer, enabled=lambda: False).check(NOW) == []

    def boom():
        raise RuntimeError("offline")
    off = UpdateChecker(boom)
    off.get(NOW.date()); wait_checked(off)
    assert off.latest is None and UpdateTrigger(off).check(NOW) == []


def test_checker_rechecks_next_day():
    calls = []
    checker = UpdateChecker(lambda: calls.append(1) or None)
    checker.get(date(2026, 12, 1)); wait_checked(checker)
    checker.get(date(2026, 12, 1))
    checker.get(date(2026, 12, 2))
    for _ in range(100):
        if len(calls) == 2:
            break
        time.sleep(0.01)
    assert len(calls) == 2


# ── 보안 감시가 방부 자신을 의심하지 않기 ─────────────────
def test_scanner_skips_own_files(tmp_path):
    system = FakeSystem()
    install = tmp_path / "AppData/Local/Programs/BangbooButler"
    scanner = SecurityScanner(tmp_path / "data", system.probes(), own_paths=[install])
    scanner.enable([])
    scanner.scan(T0)
    mine = exe(tmp_path, "AppData/Local/Programs/BangbooButler/Bangboo.exe")      # 서명 없음
    other = exe(tmp_path, "AppData/Local/Temp/evil.exe")
    system.procs = [ProcInfo(10, "Bangboo", str(mine), 1.0), ProcInfo(11, "evil", str(other), 1.0)]
    found = scanner.scan(T0)
    assert [Path(f.path).name for f in found] == ["evil.exe"]


def test_own_paths_includes_resource_dir(monkeypatch):
    monkeypatch.delattr("sys.frozen", raising=False)
    assert paths.resource_dir() in paths.own_paths()


def test_build_files_read_with_utf8():
    """Windows 기본 인코딩(cp949)으로 읽다 깨지지 않게, 빌드 설정은 항상 UTF-8로 읽어야 함."""
    spec = paths.resource("bangboo.spec").read_text(encoding="utf-8")
    assert "read_text()" not in spec
    for name in ("build.ps1", "installer/bangboo.iss"):          # PowerShell 5.1·Inno Setup이 한글을 읽도록 BOM
        assert paths.resource(*name.split("/")).read_bytes().startswith(b"\xef\xbb\xbf")


def test_checker_next_day_not_skipped_while_thread_exits():
    """확인을 끝낸 스레드가 아직 사라지기 전(같은 순간)에 다음 날 확인이 와도 건너뛰지 않음."""
    import threading
    calls, release = [], threading.Event()

    def fetch():
        calls.append(1)
        return None

    checker = UpdateChecker(fetch)
    real_refresh = checker._refresh

    def slow_exit(today):                 # 일은 끝냈지만 스레드는 아직 살아 있는 상태를 만듦
        real_refresh(today)
        release.wait(2)

    checker._refresh = slow_exit
    checker.get(date(2026, 12, 1)); wait_checked(checker)
    checker._refresh = real_refresh
    checker.get(date(2026, 12, 2))
    release.set()
    for _ in range(200):
        if len(calls) == 2:
            break
        time.sleep(0.01)
    assert len(calls) == 2


def test_std_streams_fixed_for_windowed_exe(monkeypatch):
    """콘솔 없는 .exe처럼 stdout·stderr가 None이어도 tqdm 같은 진행률 표시가 죽지 않게."""
    import sys
    from logic_core.paths import ensure_std_streams
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert ensure_std_streams() == ["stdout", "stderr"]
    sys.stderr.write("진행률 10%\r")          # 예전엔 여기서 AttributeError
    print("아무 말")
    assert ensure_std_streams() == []          # 이미 있으면 건드리지 않음


def test_std_streams_untouched_in_console():
    import sys
    from logic_core.paths import ensure_std_streams
    before = (sys.stdout, sys.stderr)
    assert ensure_std_streams() == []
    assert (sys.stdout, sys.stderr) == before
