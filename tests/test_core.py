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


# ── 끌어다 놓은 파일 ──────────────────────────────────────
def test_attachment_is_sent_this_turn_but_only_named_in_memory(tmp_path):
    from logic_core.attachments import load_attachment
    doc = tmp_path / "회의록.txt"
    doc.write_text("결론: 다음 주 금요일 배포", encoding="utf-8")
    llm = FakeLLM(answer("다음 주 금요일에 배포하기로 했어요."), answer("다시 끌어다 놓아 주세요."))
    core = LogicCore(llm, data_dir=tmp_path / "data")

    core.talk("요약해줘", now=NOW, attachments=[load_attachment(doc)])
    sent = llm.calls[0]["messages"][-1]
    assert sent["role"] == "user" and isinstance(sent["content"], list)
    assert "주인의 부탁: 요약해줘" in sent["content"][0]["text"]
    assert "결론: 다음 주 금요일 배포" in sent["content"][1]["text"]

    core.talk("그 파일 다시 봐줘", now=NOW + timedelta(minutes=1))
    history = llm.calls[1]["messages"]
    remembered = [m for m in history if m["role"] == "user" and isinstance(m["content"], str) and "회의록.txt" in m["content"]]
    assert remembered and "결론" not in remembered[0]["content"]     # 다음 대화에는 이름만
    assert all("결론: 다음 주" not in json.dumps(m, ensure_ascii=False) for m in history[:-1])


def test_talk_without_attachments_sends_plain_text(tmp_path):
    llm = FakeLLM(answer())
    LogicCore(llm, data_dir=tmp_path).talk("안녕", now=NOW)
    assert llm.calls[0]["messages"][-1] == {"role": "user", "content": "안녕"}


def test_attachment_facts_not_remembered_unless_asked(tmp_path):
    from logic_core.attachments import load_attachment
    doc = tmp_path / "발표.txt"
    doc.write_text("발표자: 김철수, 2026.11", encoding="utf-8")
    fact = {"type": "fact", "key": "포트폴리오", "value": "발표 자료 (김철수, 2026.11)"}
    llm = FakeLLM(answer(remember=[fact]), answer(remember=[fact]))
    core = LogicCore(llm, data_dir=tmp_path / "data")
    reply = core.talk("분석해줘", now=NOW, attachments=[load_attachment(doc)])
    assert reply.remembered == []                                  # 파일 내용은 저장 안 함
    reply = core.talk("이 내용 기억해줘", now=NOW + timedelta(minutes=1), attachments=[load_attachment(doc)])
    assert reply.remembered and reply.remembered[0]["value"].startswith("발표 자료")   # 부탁하면 저장


# ── 한 번에 여러 개 허락받기 (목록 창) ──────────────────────
def batch_calls(*items):
    calls = [ToolCall(f"c{i}", name, args) for i, (name, args) in enumerate(items)]
    return LLMResponse("", calls, [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls])


def move_registry(done):
    reg = ToolRegistry()
    reg.register(Tool("move", "옮기기", {"type": "object"}, lambda a: done.append(a["f"]) or "ok", "approve",
                      describe_action=lambda a: f"{a['f']} 옮기기"))
    reg.register(Tool("look", "보기", {"type": "object"}, lambda a: "목록", "free"))
    return reg


def test_batch_asks_once_and_skips_unchecked(tmp_path):
    from logic_core.core import EXCLUDED_TEXT, BatchAnswer
    done, asked, single = [], [], []
    llm = FakeLLM(batch_calls(("look", {}), ("move", {"f": "a"}), ("move", {"f": "b"}), ("move", {"f": "c"})), answer())
    core = LogicCore(llm, data_dir=tmp_path, tools=move_registry(done), approver=lambda m: single.append(m) or False,
                     batch_approver=lambda texts: asked.append(texts) or BatchAnswer([True, False, True]))
    core.talk("정리해줘", now=NOW)
    assert asked == [["a 옮기기", "b 옮기기", "c 옮기기"]] and single == []      # 읽기 도구는 목록에 안 들어감
    assert done == ["a", "c"]
    results = llm.calls[1]["messages"][-1]["content"]
    assert [r["content"] for r in results][2] == EXCLUDED_TEXT
    from logic_core.core import BATCH_ALLOWED_NOTE
    assert results[1]["content"].startswith("ok") and results[1]["content"].endswith(BATCH_ALLOWED_NOTE)
    assert BATCH_ALLOWED_NOTE not in results[0]["content"]            # 허락이 필요 없던 도구엔 안 붙음


def test_batch_closed_window_denies_all(tmp_path):
    done = []
    llm = FakeLLM(batch_calls(("move", {"f": "a"}), ("move", {"f": "b"})), answer())
    core = LogicCore(llm, data_dir=tmp_path, tools=move_registry(done), batch_approver=lambda texts: None)
    core.talk("정리해줘", now=NOW)
    assert done == []


def test_allow_rest_skips_later_questions_until_next_talk(tmp_path):
    from logic_core.core import BatchAnswer
    done, asked, single, noted = [], [], [], []
    llm = FakeLLM(batch_calls(("move", {"f": "a"}), ("move", {"f": "b"})),
                  batch_calls(("move", {"f": "c"})), answer(),
                  batch_calls(("move", {"f": "d"})), answer())
    core = LogicCore(llm, data_dir=tmp_path, tools=move_registry(done),
                     approver=lambda m: single.append(m) or True, notifier=noted.append,
                     batch_approver=lambda texts: asked.append(texts) or BatchAnswer([True, True], allow_rest=True))
    core.talk("정리해줘", now=NOW)
    assert done == ["a", "b", "c"] and single == [] and "c 옮기기" in noted   # 묻지 않아도 기록엔 남김
    core.talk("하나 더", now=NOW)
    assert single == ["d 옮기기"]                                            # 다음 부탁부터는 다시 물음


def test_single_approval_still_uses_approver(tmp_path):
    from logic_core.core import BatchAnswer
    done, single = [], []
    llm = FakeLLM(batch_calls(("move", {"f": "a"})), answer())
    core = LogicCore(llm, data_dir=tmp_path, tools=move_registry(done), approver=lambda m: single.append(m) or True,
                     batch_approver=lambda texts: BatchAnswer([False]))
    core.talk("옮겨줘", now=NOW)
    assert single == ["a 옮기기"] and done == ["a"]


def test_tool_rules_say_list_window_is_the_plan_check():
    from logic_core.core import TOOL_RULES
    assert "목록 창이 곧 계획 확인" in TOOL_RULES and "말로 먼저 계획을 묻지 말고" in TOOL_RULES


def test_truncated_last_tool_call_is_not_run(tmp_path):
    from logic_core.core import TRUNCATED_TEXT, BatchAnswer
    done, asked = [], []
    first = batch_calls(("move", {"f": "a"}), ("move", {"f": "b"}), ("move", {"f": "c"}))
    first.stop_reason = "max_tokens"                    # 길이 한도에 걸려 마지막 호출이 잘림
    llm = FakeLLM(first, answer())
    core = LogicCore(llm, data_dir=tmp_path, tools=move_registry(done),
                     batch_approver=lambda texts: asked.append(texts) or BatchAnswer([True] * len(texts)))
    reply = core.talk("정리해줘", now=NOW)
    assert asked == [["a 옮기기", "b 옮기기"]] and done == ["a", "b"]     # 잘린 c는 목록에도 실행에도 없음
    results = llm.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["c0", "c1", "c2"]      # 모든 tool_use에 결과는 돌려줌
    assert results[2]["content"] == TRUNCATED_TEXT and results[2]["is_error"]
    assert reply.tools_used[-1]["ok"] is False


def test_default_answer_limit_fits_big_batches():
    from logic_core.core import DEFAULT_MAX_TOKENS
    assert DEFAULT_MAX_TOKENS >= 4096
