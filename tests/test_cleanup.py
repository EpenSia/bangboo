"""임시 파일 정리·메모리 현황·자동 정리 테스트 (가짜 임시 폴더에서만)."""

import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from logic_core.abilities.cleanup import (
    AutoCleaner, CleanupReport, CleanupReportTrigger, CleanupSettings, MemoryStatus, analyze, clean, human_size,
    make_cleanup_tool, make_memory_tool,
)
from logic_core.settings import Settings
from logic_core.tools import ToolRegistry
from logic_core.triggers import NoticeManager

NOW = datetime(2026, 12, 1, 12, 0)


def make(path: Path, size=100, days_old=10):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    t = (NOW - timedelta(days=days_old)).timestamp()
    os.utime(path, (t, t))
    return path


@pytest.fixture
def temp(tmp_path):
    root = tmp_path / "Temp"
    make(root / "old1.tmp", 1000)
    make(root / "setup_123" / "old2.dat", 2000)
    make(root / "recent.tmp", 500, days_old=1)          # 최근 파일 → 남김
    return root


def test_human_size():
    assert human_size(0) == "0B" and human_size(1536) == "1.5KB" and human_size(3 * 1024**3) == "3.0GB"


def test_analyze_counts_only_old_files(temp):
    r = analyze([temp], min_age_days=3, now=NOW)
    assert (r.files, r.bytes, r.skipped_recent) == (2, 3000, 1)
    assert "2개" in r.summary(done=False) and "정리할 수 있어요" in r.summary(done=False)


def test_clean_removes_old_keeps_recent_and_root(temp):
    r = clean([temp], min_age_days=3, now=NOW)
    assert (r.files, r.bytes) == (2, 3000)
    assert (temp / "recent.tmp").exists() and temp.is_dir()
    assert not (temp / "setup_123").exists()              # 비게 된 폴더도 정리
    assert r.removed_dirs == 1


def test_locked_files_are_skipped(temp):
    def remove(p: Path):
        if p.name == "old1.tmp":
            raise PermissionError("다른 프로그램이 사용 중")
        p.unlink()
    r = clean([temp], 3, NOW, remove=remove)
    assert r.files == 1 and r.failed == 1 and (temp / "old1.tmp").exists()
    assert "건너뛰었어요" in r.summary(done=True)


def test_never_follows_links_outside(tmp_path, temp):
    precious = make(tmp_path / "MyDocuments" / "소중한파일.docx", 10)
    try:
        (temp / "link_to_docs").symlink_to(tmp_path / "MyDocuments", target_is_directory=True)
        (temp / "file_link.docx").symlink_to(precious)
    except OSError:
        pytest.skip("이 환경에서는 링크를 만들 수 없음")
    clean([temp], 3, NOW)
    assert precious.exists()                               # 링크 너머의 파일은 절대 안 지움


def test_missing_root_is_fine(tmp_path):
    assert clean([tmp_path / "없음"], 3, NOW).files == 0


# ── 도구 ──────────────────────────────────────────────────
def test_cleanup_tool_needs_approval_and_shows_estimate(tmp_path):
    # 도구는 실제 현재 시각으로 '며칠 지났는지' 따지므로, 이 테스트의 파일은 지금 기준으로 만든다
    # (고정 날짜 NOW 기준으로 만들면 며칠 뒤에는 '최근 파일'도 오래된 파일이 되어 실패함)
    now = datetime.now()
    temp = tmp_path / "Temp"
    for path, size, days in ((temp / "old1.tmp", 1000, 10), (temp / "setup_123" / "old2.dat", 2000, 10),
                             (temp / "recent.tmp", 500, 1)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        t = (now - timedelta(days=days)).timestamp()
        os.utime(path, (t, t))
    tool = make_cleanup_tool(lambda: 3, roots=lambda: [temp])
    assert tool.permission == "approve"
    reg = ToolRegistry()
    reg.register(tool)
    asked = []
    result = reg.execute(tool.name, {}, lambda m: asked.append(m) or False, lambda m: None)
    assert "2개" in asked[0] and "되돌릴 수 없어요" in asked[0]
    assert (temp / "old1.tmp").exists() and "허락하지 않아서" in result.content
    result = reg.execute(tool.name, {}, lambda m: True, lambda m: None)
    assert "정리했어요" in result.content and not (temp / "old1.tmp").exists()


def test_memory_tool_explains_ram_honestly():
    status = MemoryStatus(total=16 * 1024**3, used=12 * 1024**3, top=[("chrome", 3 * 1024**3), ("Code", 1024**3)])
    reg = ToolRegistry()
    reg.register(make_memory_tool(lambda: status))
    r = reg.execute("memory_status", {}, lambda m: True, lambda m: None)
    assert "75%" in r.content and "chrome 3.0GB" in r.content
    assert "억지로 비우면" in r.content


def test_memory_tool_failure():
    reg = ToolRegistry()
    reg.register(make_memory_tool(lambda: None))
    assert reg.execute("memory_status", {}, lambda m: True, lambda m: None).is_error


# ── 자동 정리 ─────────────────────────────────────────────
def test_settings_due():
    s = CleanupSettings(auto=False)
    assert not s.due(NOW)
    s.auto = True
    assert s.due(NOW)                                     # 한 번도 안 했으면 바로
    s.last_run = (NOW - timedelta(days=3)).isoformat()
    assert not s.due(NOW) and s.due(NOW + timedelta(days=4))   # 매주


def test_auto_cleaner_runs_saves_and_reports(temp, tmp_path):
    settings = CleanupSettings(auto=True, every_days=7, min_age_days=3)
    saved = []
    cleaner = AutoCleaner(lambda: settings, saved.append, roots=lambda: [temp])
    assert cleaner.run_if_due(NOW, wait=True)
    assert saved and settings.last_run == NOW.isoformat(timespec="seconds")
    assert not cleaner.run_if_due(NOW + timedelta(days=1), wait=True)   # 아직 때가 아님

    m = NoticeManager([CleanupReportTrigger(lambda: settings)], tmp_path / "n.json")
    [n] = m.poll(NOW)
    assert "자동 청소 끝!" in n.text and "2개" in n.text
    assert m.poll(NOW) == []


def test_auto_cleaner_off_does_nothing(temp):
    cleaner = AutoCleaner(lambda: CleanupSettings(auto=False), lambda s: None, roots=lambda: [temp])
    assert not cleaner.run_if_due(NOW, wait=True)
    assert (temp / "old1.tmp").exists()


def test_no_report_when_nothing_cleaned():
    s = CleanupSettings(auto=True, last_run=NOW.isoformat(), last_report={"files": 0, "finished_at": "x"})
    assert CleanupReportTrigger(lambda: s).check(NOW) == []


def test_settings_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings.load(path)
    assert s.cleanup.auto is False
    s.cleanup.auto, s.cleanup.every_days = True, 3
    s.save()
    loaded = Settings.load(path).cleanup
    assert loaded.auto is True and loaded.every_days == 3


def test_cleanup_tools_registered_in_cli_tools(tmp_path):
    from logic_core.chat import build_tools
    names = build_tools(Settings.load(tmp_path / "s.json")).names()
    assert "cleanup_temp" in names and "memory_status" in names
