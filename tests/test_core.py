"""가짜 LLM으로 로직코어 흐름을 테스트한다. (API 키·네트워크 필요 없음)"""

import json
from datetime import datetime, timedelta

import pytest

from logic_core.core import MAX_TOOL_ROUNDS, LLMResponse, LogicCore, ToolCall, parse_llm_output, summarize_tools
from logic_core.tools import Tool, ToolError, ToolRegistry

NOW = datetime(2026, 11, 23, 9, 0)


def answer(subtitle="안녕하세요!", emotion="happy", user_event="chat", remember=None):
    return {"subtitle": subtitle, "emotion": emotion, "user_event": user_event, "remember": remember or []}


def tool_call(name, args=None, id="call_1"):
    call = ToolCall(id, name, args or {})
    return LLMResponse("", [call], [{"type": "tool_use", "id": id, "name": name, "input": args or {}}])


class FakeLLM:
    """미리 정한 응답을 차례로 돌려주고, 받은 요청을 기록한다."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def chat(self, system, messages, tools, allow_tools=True):
        self.calls.append({"system": system, "messages": [dict(m) for m in messages],
                           "tools": tools, "allow_tools": allow_tools})
        r = self.responses.pop(0)
        if isinstance(r, LLMResponse):
            return r
        text = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
        return LLMResponse(text)


def registry(func=lambda a: {"날씨": "맑음"}, permission="free"):
    reg = ToolRegistry()
    reg.register(Tool("get_weather", "날씨", {"type": "object"}, func, permission))
    return reg


# ── 파싱 ──────────────────────────────────────────────────
def test_parse_extracts_json_from_extra_text():
    text = '알겠어요!\n```json\n{"subtitle": "좋아요", "emotion": "happy", "user_event": "chat", "remember": []}\n```'
    assert parse_llm_output(text)["subtitle"] == "좋아요"


def test_parse_broken_output_falls_back():
    assert parse_llm_output("JSON 아님")["emotion"] == "confused"
    assert parse_llm_output('{"subtitle": ')["emotion"] == "confused"


def test_parse_invalid_values_are_cleaned():
    data = parse_llm_output(json.dumps({"subtitle": "음", "emotion": "furious", "user_event": "dance", "remember": "x"}))
    assert data["emotion"] is None
    assert data["user_event"] == "chat"
    assert data["remember"] == []


# ── 기본 대화 흐름 ────────────────────────────────────────
def test_talk_returns_speech_made_of_ung_and_na(tmp_path):
    core = LogicCore(FakeLLM(answer()), data_dir=tmp_path)
    reply = core.talk("안녕!", now=NOW)
    assert reply.subtitle == "안녕하세요!"
    assert set(reply.speech) <= set("웅나 !.?~")
    assert reply.tools_used == []


def test_praise_event_changes_state(tmp_path):
    core = LogicCore(FakeLLM(answer(user_event="praise")), data_dir=tmp_path)
    before = core.state.mood
    core.talk("잘했어!", now=NOW)
    assert core.state.mood > before


def test_invalid_emotion_uses_state_emotion(tmp_path):
    core = LogicCore(FakeLLM(answer(emotion="???")), data_dir=tmp_path)
    core.state.energy = 5
    reply = core.talk("안녕", now=NOW)
    assert reply.emotion == "sleepy"


def test_remember_stores_fact_and_episode(tmp_path):
    remember = [
        {"type": "fact", "key": "이름", "value": "민준"},
        {"type": "episode", "text": "주인이 다음 주에 시험을 본다", "importance": "4"},
        {"type": "fact", "key": "", "value": "빈 키는 무시"},
    ]
    core = LogicCore(FakeLLM(answer(remember=remember)), data_dir=tmp_path)
    reply = core.talk("난 민준이야. 다음 주에 시험 봐", now=NOW)
    assert core.memory.facts.get("이름") == "민준"
    assert core.memory.episodes.episodes[0].importance == 4
    assert len(reply.remembered) == 2


def test_memory_and_state_go_into_next_prompt(tmp_path):
    llm = FakeLLM(
        answer(remember=[{"type": "episode", "text": "주인이 다음 주에 시험을 본다", "importance": 4}]),
        answer(subtitle="시험 잘 봐요!"),
    )
    core = LogicCore(llm, data_dir=tmp_path)
    core.talk("다음 주에 시험 봐", now=NOW)
    core.talk("시험 준비 중이야", now=NOW + timedelta(days=2))

    second = llm.calls[1]
    assert "시험을 본다" in second["system"]
    assert "[방부 현재 상태]" in second["system"]
    assert second["messages"][0]["content"] == "다음 주에 시험 봐"
    assert second["messages"][-1]["content"] == "시험 준비 중이야"


def test_state_and_memory_persist_between_runs(tmp_path):
    core = LogicCore(FakeLLM(answer(user_event="praise", remember=[{"type": "fact", "key": "이름", "value": "민준"}])), data_dir=tmp_path)
    core.talk("잘했어, 난 민준이야", now=NOW)
    mood = core.state.mood

    reloaded = LogicCore(FakeLLM(), data_dir=tmp_path)
    assert reloaded.memory.facts.get("이름") == "민준"
    assert reloaded.state.mood == pytest.approx(mood, abs=0.01)   # 다시 켤 때 wake()로 아주 조금 변할 수 있음


def test_broken_llm_output_does_not_crash(tmp_path):
    core = LogicCore(FakeLLM("서버 오류..."), data_dir=tmp_path)
    reply = core.talk("안녕", now=NOW)
    assert reply.emotion == "confused"
    assert reply.speech.endswith("?")


# ── 도구 호출 ─────────────────────────────────────────────
def test_tool_call_result_is_sent_back_to_llm(tmp_path):
    llm = FakeLLM(tool_call("get_weather"), answer(subtitle="지금 맑아요!"))
    core = LogicCore(llm, data_dir=tmp_path, tools=registry())
    reply = core.talk("오늘 날씨 어때?", now=NOW)

    assert reply.subtitle == "지금 맑아요!"
    assert reply.tools_used[0]["name"] == "get_weather" and reply.tools_used[0]["ok"]
    assert llm.calls[0]["tools"][0]["name"] == "get_weather"

    second = llm.calls[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["content"][0]["type"] == "tool_use"
    result = second[-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "call_1"
    assert "맑음" in result["content"] and result["is_error"] is False


def test_short_term_memory_keeps_tool_summary(tmp_path):
    # 도구를 썼다는 기록이 남아야 다음 턴에 같은 일을 다시 하지 않음
    core = LogicCore(FakeLLM(tool_call("get_weather"), answer(subtitle="맑아요")), data_dir=tmp_path, tools=registry())
    core.talk("날씨?", now=NOW)
    assert core.memory.short.to_messages() == [
        {"role": "user", "content": "날씨?"},
        {"role": "assistant", "content": "[사용한 도구: get_weather → 성공]\n맑아요"},
    ]


def test_short_term_memory_without_tools_is_plain(tmp_path):
    core = LogicCore(FakeLLM(answer(subtitle="안녕!")), data_dir=tmp_path)
    core.talk("안녕", now=NOW)
    assert core.memory.short.to_messages()[-1]["content"] == "안녕!"


def test_summarize_tools_format():
    used = [
        {"name": "get_weather", "input": {}, "ok": True},
        {"name": "launch_app", "input": {"app": "메모장"}, "ok": False},
    ]
    assert summarize_tools(used) == "[사용한 도구: get_weather → 성공, launch_app(app=메모장) → 실패]\n"
    assert summarize_tools([]) == ""


def test_previous_tool_summary_reaches_next_prompt(tmp_path):
    llm = FakeLLM(tool_call("get_weather"), answer(subtitle="맑아요"), answer(subtitle="천만에요"))
    core = LogicCore(llm, data_dir=tmp_path, tools=registry())
    core.talk("날씨?", now=NOW)
    core.talk("고마워", now=NOW)
    history = llm.calls[2]["messages"]
    assert history[1]["content"].startswith("[사용한 도구: get_weather → 성공]")


def test_rules_forbid_unrequested_actions():
    from logic_core.core import TOOL_RULES
    assert "분명하게 요청했을 때만" in TOOL_RULES
    assert "이미 한 일을 다시 하지 않는다" in TOOL_RULES


def test_core_wakes_up_with_charged_energy(tmp_path):
    first = LogicCore(FakeLLM(answer()), data_dir=tmp_path, now=NOW)
    first.state.energy = 5
    first.state.last_update = first.state.last_interaction = NOW
    first.save()
    later = LogicCore(FakeLLM(), data_dir=tmp_path, now=NOW + timedelta(days=7))
    assert later.state.energy == 100


def test_successful_tool_gives_task_done(tmp_path):
    core = LogicCore(FakeLLM(tool_call("get_weather"), answer()), data_dir=tmp_path, tools=registry())
    energy = core.state.energy
    core.talk("날씨?", now=NOW)
    # chat(-2) + task_done(-10)
    assert core.state.energy == energy - 12


def test_failed_tool_gives_task_fail_and_error_flag(tmp_path):
    def fail(_):
        raise ToolError("서버 연결 실패")

    llm = FakeLLM(tool_call("get_weather"), answer(subtitle="날씨를 못 가져왔어요"))
    core = LogicCore(llm, data_dir=tmp_path, tools=registry(fail))
    mood = core.state.mood
    reply = core.talk("날씨?", now=NOW)
    assert reply.tools_used[0]["ok"] is False
    assert llm.calls[1]["messages"][-1]["content"][0]["is_error"] is True
    assert core.state.mood < mood + 3   # task_fail로 기분이 깎임


def test_approve_tool_uses_approver(tmp_path):
    asked = []
    core = LogicCore(
        FakeLLM(tool_call("get_weather"), answer()), data_dir=tmp_path,
        tools=registry(permission="approve"), approver=lambda m: asked.append(m) or False,
    )
    reply = core.talk("날씨?", now=NOW)
    assert len(asked) == 1
    assert "허락하지 않아서" in reply.tools_used[0]["result"]


def test_default_approver_denies(tmp_path):
    core = LogicCore(FakeLLM(tool_call("get_weather"), answer()), data_dir=tmp_path, tools=registry(permission="approve"))
    reply = core.talk("날씨?", now=NOW)
    assert "허락하지 않아서" in reply.tools_used[0]["result"]


def test_tool_rounds_are_limited(tmp_path):
    responses = [tool_call("get_weather", id=f"c{i}") for i in range(MAX_TOOL_ROUNDS)] + [answer(subtitle="끝!")]
    llm = FakeLLM(*responses)
    core = LogicCore(llm, data_dir=tmp_path, tools=registry())
    reply = core.talk("날씨 계속 봐줘", now=NOW)
    assert reply.subtitle == "끝!"
    assert len(llm.calls) == MAX_TOOL_ROUNDS + 1
    assert llm.calls[-1]["allow_tools"] is False
    assert all(c["allow_tools"] for c in llm.calls[:-1])


# ── 형식이 틀리거나 잘린 답 ──
def test_truncated_json_keeps_the_subtitle():
    cut = '{"subtitle": "회사 규모는 약 50명이에요.", "emotion": "happy", "remember": [{"type'
    data = parse_llm_output(cut)
    assert data["subtitle"] == "회사 규모는 약 50명이에요." and data["emotion"] == "happy"


def test_bad_format_is_asked_again_once(tmp_path):
    llm = FakeLLM("주식회사 예시는 직원 50명 규모의 회사예요.", answer("직원 약 50명 규모예요."))
    core = LogicCore(llm, data_dir=tmp_path)
    reply = core.talk("예시 회사 알려줘", now=NOW)
    assert reply.subtitle == "직원 약 50명 규모예요."
    assert len(llm.calls) == 2 and llm.calls[1]["allow_tools"] is False
    assert "JSON 형식" in llm.calls[1]["messages"][-1]["content"]


def test_failed_answer_is_not_repeated_from_memory(tmp_path):
    llm = FakeLLM("엉뚱한 글", "또 엉뚱한 글")
    core = LogicCore(llm, data_dir=tmp_path)
    reply = core.talk("뭐라고?", now=NOW)
    assert reply.subtitle == "어... 잘 못 알아들었어요."
    last = core.memory.short.to_messages()[-1]["content"]
    assert "잘 못 알아들었어요" not in last and "제대로 답하지 못했어요" in last
