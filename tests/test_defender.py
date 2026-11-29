"""Windows Defender 실시간 보호 확인 테스트 (PowerShell 출력은 가짜로)."""

import time
from datetime import datetime, timedelta

import pytest

from logic_core.security.defender import (
    DefenderStatus, DefenderStatusCache, DefenderTrigger, parse_status,
)
from logic_core.triggers import NoticeManager

NOW = datetime(2026, 12, 1, 10, 0)


def test_parse_status():
    s = parse_status('{"RealTimeProtectionEnabled":false,"AMRunningMode":"Normal","AntivirusSignatureAge":2}')
    assert s == DefenderStatus(realtime=False, running_mode="Normal", signature_age_days=2)
    assert parse_status("") is None
    assert parse_status("에러 메시지") is None
    assert parse_status('{"AntivirusSignatureAge":4294967295}').signature_age_days is None   # '모름' 값


@pytest.mark.parametrize("status, text", [
    (DefenderStatus(True, "Normal", 1), "실시간 보호 켜짐"),
    (DefenderStatus(False, "Normal"), "꺼짐"),
    (DefenderStatus(False, "Passive Mode"), "다른 백신"),
    (DefenderStatus(None), "확인하지 못함"),
])
def test_summary(status, text):
    assert text in status.summary()


class Ready:
    """이미 확인이 끝난 캐시처럼 동작."""

    def __init__(self, status):
        self.status = status

    def get(self, now=None):
        return self.status


def check(status, enabled=True):
    return DefenderTrigger(Ready(status), lambda: enabled).check(NOW)


def test_realtime_off_warns():
    [n] = check(DefenderStatus(False, "Normal", 1))
    assert "실시간 보호가 꺼져" in n.text and n.priority == "warn" and n.emotion == "angry"


def test_no_warning_when_other_antivirus():
    assert check(DefenderStatus(False, "Passive Mode")) == []     # 다른 백신이 지키는 중 → 정상


def test_no_warning_when_unknown_or_on():
    assert check(None) == []
    assert check(DefenderStatus(True, "Normal", 1)) == []


def test_only_when_security_watch_enabled():
    assert check(DefenderStatus(False, "Normal"), enabled=False) == []


def test_old_signatures_info():
    [n] = check(DefenderStatus(True, "Normal", 9))
    assert "9일" in n.text and n.priority == "info"


def test_once_per_day(tmp_path):
    m = NoticeManager([DefenderTrigger(Ready(DefenderStatus(False, "Normal")), lambda: True)], tmp_path / "n.json")
    assert len(m.poll(NOW)) == 1
    assert m.poll(NOW + timedelta(hours=2)) == []
    assert len(m.poll(NOW + timedelta(days=1))) == 1


def test_cache_refreshes_in_background_every_30_min():
    calls = []
    cache = DefenderStatusCache(lambda: calls.append(1) or DefenderStatus(True, "Normal", 1))
    cache.get(NOW)                                     # 배경에서 확인 시작
    for _ in range(200):
        if cache.checked_at:
            break
        time.sleep(0.01)
    assert cache.get(NOW + timedelta(minutes=10)).realtime is True
    assert len(calls) == 1                             # 30분 안에는 다시 안 읽음
    cache.get(NOW + timedelta(minutes=31))
    for _ in range(200):
        if len(calls) == 2:
            break
        time.sleep(0.01)
    assert len(calls) == 2


def test_report_includes_defender(tmp_path):
    from logic_core.security.assistant import make_security_report_tool
    from logic_core.security.probes import Probes
    from logic_core.security.scanner import SecurityScanner
    scanner = SecurityScanner(tmp_path, Probes(run_entries=lambda: {}, startup_folders=lambda: []))
    scanner.enable([str(tmp_path)])
    cache = DefenderStatusCache(lambda: None)
    cache.status = DefenderStatus(False, "Normal")
    report = make_security_report_tool(scanner, cache).func({})
    assert report["Windows Defender"] == "실시간 보호 꺼짐!"
