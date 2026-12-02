"""안정성 묶음 테스트: 로그, 자동 실행 명령, 모델·예산·사용량, 프롬프트 캐싱, 알림 규칙."""

import json
import logging
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop import autostart
from desktop.ui_logic import TAB_GENERAL, settings_target
from logic_core.core import CACHE_MARK, LLMResponse, LogicCore, system_blocks
from logic_core.logs import get_logger, setup_logging
from logic_core.settings import GeneralSettings, Settings
from logic_core.tools import ToolRegistry
from logic_core.triggers import NoticeManager
from logic_core.usage import (
    PRICES, BudgetTrigger, Usage, UsageTracker, make_usage_tool, month_key, over_budget, usage_from_response,
)

NOW = datetime(2026, 12, 10, 12, 0)


# ── 로그 ──────────────────────────────────────────────────
def test_log_file_and_key_redaction(tmp_path):
    path = setup_logging(tmp_path / "logs")
    log = get_logger("test")
    log.warning("키 오류: sk-ant-api03-ABCdef_123-xyz 가 잘못됨")
    log.info("인자에도 %s", "sk-ant-zzzz9999")
    for h in logging.getLogger("bangboo").handlers:
        h.flush()
    text = path.read_text(encoding="utf-8")
    assert "키 오류" in text and "sk-ant-***" in text
    assert "ABCdef" not in text and "zzzz9999" not in text
    sys.excepthook = sys.__excepthook__


def test_log_number_formats_still_work(tmp_path, capsys):
    """키 가리기 필터가 숫자를 글자로 바꾸면 '%d', '%.2f'가 깨져서 'Logging error'가 남."""
    path = setup_logging(tmp_path / "logs")
    log = get_logger("test")
    log.info("말소리 %d개, 예산 %.2f, 이름 %s", 18, 3.5, "웅나")
    log.info("오류 객체 %s", ValueError("sk-ant-secret123 가 섞임"))
    log.info("이름 붙인 인자 %(n)d개", {"n": 3})
    for h in logging.getLogger("bangboo").handlers:
        h.flush()
    text = path.read_text(encoding="utf-8")
    assert "말소리 18개, 예산 3.50, 이름 웅나" in text and "이름 붙인 인자 3개" in text
    assert "secret123" not in text
    assert "Logging error" not in capsys.readouterr().err
    sys.excepthook = sys.__excepthook__


def test_setup_twice_does_not_duplicate(tmp_path):
    setup_logging(tmp_path / "logs")
    setup_logging(tmp_path / "logs")
    assert len(logging.getLogger("bangboo").handlers) == 1
    sys.excepthook = sys.__excepthook__


# ── 자동 실행 ─────────────────────────────────────────────
def test_launch_command_uses_runner_script():
    cmd = autostart.launch_command()
    assert "run_bangboo.pyw" in cmd and cmd.startswith('"')
    assert (autostart.app_base_dir() / "desktop").is_dir()


def test_launch_command_when_frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "C:\\Program Files\\Bangboo\\Bangboo.exe")
    assert autostart.launch_command() == '"C:\\Program Files\\Bangboo\\Bangboo.exe"'


def test_autostart_off_outside_windows():
    if sys.platform == "win32":
        pytest.skip("Windows에서는 실제 레지스트리를 건드리지 않음")
    assert autostart.is_enabled() is False
    with pytest.raises(OSError):
        autostart.set_enabled(True)


def test_runner_script_exists():
    assert (autostart.app_base_dir() / "run_bangboo.pyw").is_file()


# ── 사용량 / 비용 ─────────────────────────────────────────
def test_cost_calculation():
    u = Usage(input=1_000_000, output=1_000_000, cache_write=0, cache_read=0, calls=1)
    assert u.cost("claude-sonnet-5-5") == pytest.approx(12.0)      # $2 + $10
    assert u.cost("claude-haiku-5-5") == pytest.approx(0.6)        # $0.10 + $0.50
    assert Usage(cache_read=1_000_000).cost("claude-sonnet-5-5") == pytest.approx(0.10)
    assert Usage(cache_write=1_000_000).cost("claude-opus-5-5") == pytest.approx(5.0)   # 입력 × 1.25
    assert u.cost("unknown-model") is None


def test_usage_from_response_handles_missing_fields():
    u = usage_from_response(SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=None))
    assert (u.input, u.output, u.cache_write, u.cache_read, u.calls) == (100, 20, 0, 0, 1)


def test_tracker_accumulates_per_month_and_persists(tmp_path):
    t = UsageTracker(tmp_path / "usage.json")
    t.record("claude-haiku-5-5", Usage(input=1000, output=100, calls=1), NOW)
    t.record("claude-haiku-5-5", Usage(input=1000, output=100, calls=1), NOW)
    t.record("claude-sonnet-5-5", Usage(input=500, output=50, calls=1), NOW - timedelta(days=40))   # 지난달
    again = UsageTracker(tmp_path / "usage.json")
    this_month = again.month(month_key(NOW))
    assert this_month["claude-haiku-5-5"].calls == 2 and "claude-sonnet-5-5" not in this_month
    assert "2번 호출" in again.summary(month_key(NOW))


def test_tracker_broken_file(tmp_path):
    (tmp_path / "usage.json").write_bytes("{깨짐".encode("cp949"))
    assert UsageTracker(tmp_path / "usage.json").month() == {}


def spend(tracker, dollars, model="claude-sonnet-5-5"):
    tracker.record(model, Usage(output=int(dollars / 10 * 1_000_000), calls=1), NOW)   # 출력 $10/MTok


def test_budget_steps_once_each(tmp_path):
    t = UsageTracker(tmp_path / "usage.json")
    m = NoticeManager([BudgetTrigger(t, lambda: 10.0)], tmp_path / "n.json")
    spend(t, 3)
    assert m.poll(NOW) == []
    spend(t, 3)                                                   # $6 → 50%
    [n] = m.poll(NOW)
    assert n.id.endswith(":50") and n.priority == "info"
    spend(t, 3)                                                   # $9 → 80%
    assert m.poll(NOW)[0].id.endswith(":80")
    spend(t, 2)                                                   # $11 → 100%
    [n] = m.poll(NOW)
    assert n.id.endswith(":100") and n.priority == "urgent" and "다 썼어요" in n.text
    assert m.poll(NOW) == []


def test_budget_off_and_over(tmp_path):
    t = UsageTracker(tmp_path / "usage.json")
    spend(t, 5)
    assert BudgetTrigger(t, lambda: 0).check(NOW) == []
    assert not over_budget(t, 0)
    # over_budget은 '이번 달' 기준이라 NOW가 아니라 실제 현재 달에 기록해야 함
    t.record("claude-sonnet-5-5", Usage(output=600_000, calls=1))
    assert over_budget(t, 5.0)


def test_usage_tool(tmp_path):
    t = UsageTracker(tmp_path / "usage.json")
    t.record("claude-haiku-5-5", Usage(input=1000, output=500, calls=1))
    reg = ToolRegistry()
    reg.register(make_usage_tool(t, lambda: 5.0))
    r = reg.execute("usage_report", {}, lambda m: True, lambda m: None)
    data = json.loads(r.content)
    assert "1번 호출" in data["사용량"] and "$5.00" in data["예산"] and "Console" in data["주의"]


# ── 프롬프트 캐싱 ─────────────────────────────────────────
def test_system_blocks_marks_static_part():
    blocks = system_blocks("캐릭터와 규칙" + CACHE_MARK + "지금 상태")
    assert blocks[0] == {"type": "text", "text": "캐릭터와 규칙", "cache_control": {"type": "ephemeral"}}
    assert "cache_control" not in blocks[1] and blocks[1]["text"].endswith("지금 상태")
    assert system_blocks("경계 없음") == "경계 없음"


class Capture:
    def __init__(self):
        self.systems = []

    def chat(self, system, messages, tools, allow_tools=True):
        self.systems.append(system)
        return LLMResponse(json.dumps({"subtitle": "네", "emotion": "happy", "user_event": "chat", "remember": []}))


def test_static_prompt_part_is_identical_between_turns(tmp_path):
    """캐시가 맞으려면 앞부분이 매번 똑같아야 함 (상태·시각·기억은 뒷부분에만)."""
    llm = Capture()
    core = LogicCore(llm, data_dir=tmp_path, now=NOW)
    core.talk("안녕", now=NOW)
    core.state.mood = -50
    core.memory.facts.set("이름", "민준")
    core.talk("나 기억해?", now=NOW + timedelta(hours=3))
    first, second = (s.split(CACHE_MARK) for s in llm.systems)
    assert first[0] == second[0]
    assert first[1] != second[1] and "민준" in second[1] and "민준" not in second[0]


# ── 일반 설정 / 알림 규칙 ─────────────────────────────────
def test_general_settings_roundtrip_and_validation(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings.load(path)
    assert s.general == GeneralSettings()
    s.general.model_chat, s.general.budget_usd, s.general.quiet_start = "claude-haiku-5-5", 5.0, "01:00"
    s.save()
    g = Settings.load(path).general
    assert (g.model_chat, g.budget_usd, g.quiet_start) == ("claude-haiku-5-5", 5.0, "01:00")
    bad = GeneralSettings.from_dict({"quiet_start": "25시", "budget_usd": -3, "daily_limit": -1})
    assert bad.quiet_start == "23:00" and bad.budget_usd == 0 and bad.daily_limit == 0


def test_notice_policy_from_settings(tmp_path):
    policy = GeneralSettings(quiet_start="01:00", quiet_end="06:00", daily_limit=2).notice_policy()
    assert policy.is_quiet(time(3, 0)) and not policy.is_quiet(time(6, 35))
    assert policy.daily_limit == 2
    assert not GeneralSettings(quiet_start="00:00", quiet_end="00:00").notice_policy().is_quiet(time(3, 0))


@pytest.mark.parametrize("text, tab", [
    ("모델 바꾸고 싶어", TAB_GENERAL), ("예산 설정 열어줘", TAB_GENERAL), ("조용한 시간 바꿀래", TAB_GENERAL),
    ("하루 알림 횟수 줄여줘", TAB_GENERAL), ("/general", TAB_GENERAL),
    ("이번 달 비용 얼마야?", None), ("자동 실행 목록 보여줘", None),
])
def test_general_intents(text, tab):
    assert settings_target(text) == tab
