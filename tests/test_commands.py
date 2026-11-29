import pytest
from datetime import datetime, timedelta

from logic_core.commands import parse_energy_command
from logic_core.state import BangbooState


@pytest.mark.parametrize("text, expected", [
    ("/energy charge Full", 100),
    ("/energy charge full", 100),
    ("/energy charge MAX", 100),
    ("/energy charge 50%", 50),
    ("/energy charge 50", 50),
    ("/energy charge 0%", 0),
    ("/energy charge 12.5%", 12.5),
    ("/ENERGY CHARGE 100%", 100),
])
def test_parse_charge(text, expected):
    assert parse_energy_command(text) == expected


def test_parse_show_only():
    assert parse_energy_command("/energy") is None


@pytest.mark.parametrize("text", [
    "/energy charge", "/energy charge 150%", "/energy charge -10%",
    "/energy charge half", "/energy drain 50%", "/energy charge 50 %",
])
def test_parse_invalid(text):
    with pytest.raises(ValueError):
        parse_energy_command(text)


def test_set_energy_applies_elapsed_time_first():
    t0 = datetime(2026, 11, 30, 4, 0)
    s = BangbooState(energy=5, mood=10, last_update=t0, last_interaction=t0)
    s.set_energy(100, t0 + timedelta(hours=3))
    assert s.energy == 100                 # 3시간 소모분이 설정값에서 깎이지 않음
    assert s.last_update == t0 + timedelta(hours=3)
    assert s.mood == pytest.approx(0)      # 기분은 시간 경과만 반영 (10 - 15 → 0)


# ── 공통 명령 처리 (터미널·상주 앱 공용) ──────────────────
from logic_core.commands import handle_command, help_text, is_command
from logic_core.core import LogicCore
from logic_core.tools import Tool, ToolRegistry


class NoLLM:
    """명령은 LLM을 부르면 안 된다. 부르면 테스트 실패."""

    def chat(self, *args, **kwargs):
        raise AssertionError("명령이 LLM으로 넘어갔어요")


def make_core(tmp_path):
    reg = ToolRegistry()
    reg.register(Tool("get_weather", "날씨 조회", {"type": "object"}, lambda a: "맑음"))
    return LogicCore(NoLLM(), data_dir=tmp_path, tools=reg)


def test_is_command():
    assert is_command("/memory") and is_command("  /help")
    assert not is_command("메모장 켜줘")


def test_help_includes_extra_commands():
    text = help_text([("/quit", "종료")])
    assert "/memory" in text and "/quit" in text


def test_state_and_tools_commands(tmp_path):
    core = make_core(tmp_path)
    assert "[방부 현재 상태]" in handle_command(core, "/state")
    assert "get_weather [free]" in handle_command(core, "/tools")


def test_memory_command_lists_facts_and_episodes(tmp_path):
    core = make_core(tmp_path)
    core.memory.facts.set("근황", "이직 준비 중")
    core.memory.episodes.add("주인이 시험에 합격했다", importance=5)
    out = handle_command(core, "/memory")
    assert "이직 준비 중" in out and "합격" in out and "중요도 5" in out


def test_energy_command_sets_and_saves(tmp_path):
    core = make_core(tmp_path)
    out = handle_command(core, "/energy charge full")
    assert "100%로 맞췄어요" in out and core.state.energy == 100
    assert (tmp_path / "state.json").exists()
    assert "현재 에너지" in handle_command(core, "/energy")
    assert "사용법" in handle_command(core, "/energy charge lots")


def test_unknown_command_never_reaches_llm(tmp_path):
    out = handle_command(make_core(tmp_path), "/memroy")
    assert "모르는 명령" in out and "/memory" in out


def test_command_is_case_insensitive(tmp_path):
    assert "[방부 현재 상태]" in handle_command(make_core(tmp_path), "/STATE")
