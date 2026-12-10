"""Claude 웹 검색(서버 도구) 연결 테스트 — 가짜 응답 객체로 검증 (네트워크 없음)."""

from types import SimpleNamespace as NS

from desktop.ui_logic import sources_line
from logic_core.core import (
    AnthropicLLM, LLMResponse, LogicCore, merge_responses, parse_response, web_search_tool,
)
from logic_core.usage import Usage, UsageTracker, usage_from_response


class Block(NS):
    def model_dump(self, exclude_none=True):
        return {k: v for k, v in self.__dict__.items() if not (exclude_none and v is None)}


def resp(*blocks, stop="end_turn", searches=0):
    usage = NS(input_tokens=10, output_tokens=5, cache_creation_input_tokens=0, cache_read_input_tokens=0,
               server_tool_use=NS(web_search_requests=searches))
    return NS(content=list(blocks), stop_reason=stop, usage=usage)


SEARCH = Block(type="server_tool_use", id="srv_1", name="web_search", input={"query": "바카티오 회사 규모"})
RESULTS = Block(type="web_search_tool_result", tool_use_id="srv_1",
                content=[Block(type="web_search_result", url="https://www.example.co.kr/about", title="회사 소개")])
CITED = Block(type="text", text='직원 30명 규모', citations=[NS(url="https://www.example.co.kr/about", title="회사 소개")])


def test_parse_response_keeps_search_blocks_and_sources():
    out = parse_response(resp(SEARCH, RESULTS, Block(type="text", text='{"subtitle": "', citations=None), CITED,
                              Block(type="text", text='예요.", "emotion": "happy"}', citations=None)))
    assert out.text == '{"subtitle": "직원 30명 규모예요.", "emotion": "happy"}'
    assert out.server_tools == [{"name": "web_search", "input": {"query": "바카티오 회사 규모"}, "ok": True,
                                 "result": "결과 1개"}]
    assert out.sources == [{"title": "회사 소개", "url": "https://www.example.co.kr/about"}]
    assert [b["type"] for b in out.content][:2] == ["server_tool_use", "web_search_tool_result"]


def test_search_error_is_marked_failed():
    err = Block(type="web_search_tool_result", tool_use_id="srv_1",
                content=NS(type="web_search_tool_result_error", error_code="too_many_requests"))
    out = parse_response(resp(SEARCH, err))
    assert out.server_tools[0]["ok"] is False and out.server_tools[0]["result"] == "too_many_requests"


def test_merge_pause_turn_parts():
    a = parse_response(resp(SEARCH, RESULTS, stop="pause_turn"))
    b = parse_response(resp(CITED))
    m = merge_responses(a, b)
    assert m.stop_reason == "end_turn" and len(m.server_tools) == 1 and len(m.sources) == 1


class FakeClient:
    def __init__(self, *responses, fail_first=None):
        self.responses, self.requests, self.fail_first = list(responses), [], fail_first

    @property
    def messages(self):
        return self

    def create(self, **kwargs):
        self.requests.append(kwargs)
        if self.fail_first:
            e, self.fail_first = self.fail_first, None
            raise e
        return self.responses.pop(0)


def make_llm(client, search=True):
    llm = object.__new__(AnthropicLLM)       # anthropic 패키지 없이 만들기
    llm.client, llm.model, llm.doc_model, llm.max_tokens = client, "claude-haiku-5-5", "claude-haiku-5-5", 1200
    recorded = []
    llm.on_usage = lambda model, u: recorded.append(u)
    llm.web_search, llm._web_search_blocked = (lambda: search), False
    llm.search_domains = lambda: []
    return llm, recorded


def test_web_search_tool_is_declared_when_on():
    client = FakeClient(resp(CITED), resp(CITED), resp(CITED))
    llm, _ = make_llm(client)
    llm.chat("sys", [{"role": "user", "content": "hi"}], [])
    assert client.requests[0]["tools"] == [web_search_tool()]
    assert client.requests[0]["max_tokens"] >= 2400          # 인용하며 답하면 길어져서 넉넉하게
    llm.chat("sys", [], [], allow_tools=False)               # 마지막 답: 선언은 남기고 사용만 막음
    assert client.requests[1]["tools"] == [web_search_tool()]
    assert client.requests[1]["tool_choice"] == {"type": "none"}
    llm.web_search = lambda: False
    llm.chat("sys", [], [{"name": "x"}])
    assert client.requests[2]["tools"] == [{"name": "x"}] and client.requests[2]["max_tokens"] == 1200


def test_pause_turn_is_continued():
    client = FakeClient(resp(SEARCH, RESULTS, stop="pause_turn", searches=1), resp(CITED))
    llm, recorded = make_llm(client)
    out = llm.chat("sys", [{"role": "user", "content": "q"}], [])
    assert out.text == "직원 30명 규모" and len(client.requests) == 2
    assert client.requests[1]["messages"][-1]["role"] == "assistant"
    assert sum(u.web_searches for u in recorded) == 1


def test_org_disabled_web_search_falls_back_without_it():
    client = FakeClient(resp(CITED), fail_first=Exception("400 invalid_request_error: web search is not enabled"))
    llm, _ = make_llm(client)
    out = llm.chat("sys", [], [])
    assert out.text == "직원 30명 규모" and "tools" not in client.requests[1]
    assert llm._web_search_blocked is True


def test_usage_counts_search_cost(tmp_path):
    u = usage_from_response(resp(searches=2).usage)
    assert u.web_searches == 2
    assert abs(Usage(web_searches=100).cost("claude-haiku-5-5") - 1.0) < 1e-9
    t = UsageTracker(tmp_path / "u.json")
    t.record("claude-haiku-5-5", u)
    assert "웹 검색 2번" in t.summary()


def test_core_reports_search_and_sources(tmp_path):
    class LLM:
        def chat(self, system, messages, tools, allow_tools=True):
            return LLMResponse('{"subtitle": "직원 30명 규모예요.", "emotion": "happy"}',
                               server_tools=[{"name": "web_search", "input": {"query": "q"}, "ok": True, "result": ""}],
                               sources=[{"title": "회사 소개", "url": "https://example.co.kr/a"}])
    core = LogicCore(LLM(), data_dir=tmp_path)
    reply = core.talk("회사 알려줘")
    assert reply.tools_used[0]["name"] == "web_search"
    assert reply.sources == [{"title": "회사 소개", "url": "https://example.co.kr/a"}]
    assert "web_search" in core.memory.short.to_messages()[-1]["content"]


def test_sources_line():
    src = [{"url": f"https://www.s{i}.com/x"} for i in range(5)] + [{"url": "https://www.s0.com/y"}]
    assert sources_line(src) == "출처: s0.com · s1.com · s2.com (+2)"
    assert sources_line([]) == ""


def test_repair_keeps_search_results(tmp_path):
    """잘린 답을 다시 받을 때 검색 결과 블록까지 함께 보낸다."""
    calls = []

    class LLM:
        def chat(self, system, messages, tools, allow_tools=True):
            calls.append([dict(m) for m in messages])
            if len(calls) == 1:
                return LLMResponse('{"subtitle": "주', content=[{"type": "web_search_tool_result", "x": 1},
                                                              {"type": "text", "text": '{"subtitle": "주'}],
                                   stop_reason="max_tokens")
            return LLMResponse('{"subtitle": "직원 30명 규모예요.", "emotion": "happy"}')

    reply = LogicCore(LLM(), data_dir=tmp_path).talk("회사 알려줘")
    assert reply.subtitle == "직원 30명 규모예요."
    assert calls[1][-2]["content"][0]["type"] == "web_search_tool_result"


def test_fit_bubble_cuts_long_answers_at_sentence_end():
    from desktop.ui_logic import fit_bubble
    short = "짧은 답이에요."
    assert fit_bubble(short) == short
    long = "바카티오는 2022년에 세워진 회사예요. " * 10
    out = fit_bubble(long)
    assert out.endswith("(전체는 대화 기록에서 볼 수 있어요)") and len(out) < 140
    assert fit_bubble(long, has_sources=True).endswith("(전체·출처는 대화 기록에서 볼 수 있어요)")
    assert out.split(" …")[0].endswith("예요.")


def test_search_results_become_sources_when_answer_has_no_citations():
    out = parse_response(resp(SEARCH, RESULTS, Block(type="text", text='{"subtitle": "30명이에요."}', citations=None)))
    assert out.sources == [{"title": "회사 소개", "url": "https://www.example.co.kr/about"}]


# ── 검색 사이트 제한 ("잡코리아, 사람인에서 찾아줘") ──
from logic_core.abilities.web import SearchScope, make_limit_sites_tool, scope_domain  # noqa: E402
from logic_core.tools import ToolRegistry  # noqa: E402


def run_scope_tool(confirm, enabled=True, sites=None):
    scope = SearchScope()
    reg = ToolRegistry()
    reg.register(make_limit_sites_tool(scope, confirm, lambda: enabled))
    sites = sites or [{"name": "잡코리아", "url": "https://www.jobkorea.co.kr/"}, {"name": "사람인", "url": "saramin.co.kr"}]
    r = reg.execute("limit_search_sites", {"sites": sites}, lambda m: False, lambda m: None)
    return scope, r


def test_scope_tool_uses_confirmed_urls():
    seen = []
    scope, r = run_scope_tool(lambda p: seen.append(p) or [x["url"] for x in p])
    assert seen[0][1]["url"] == "https://saramin.co.kr"            # 주소 앞 https:// 채워서 보여 줌
    assert scope.domains == ["jobkorea.co.kr", "saramin.co.kr"] and not r.is_error


def test_scope_tool_takes_user_edits_and_cancel():
    scope, _ = run_scope_tool(lambda p: ["https://www.jobplanet.co.kr/companies"])
    assert scope.domains == ["jobplanet.co.kr"]
    scope, r = run_scope_tool(lambda p: None)
    assert scope.domains == [] and "취소" in r.content


def test_scope_tool_needs_web_search_on():
    scope, r = run_scope_tool(lambda p: [x["url"] for x in p], enabled=False)
    assert r.is_error and scope.domains == []


def test_scope_domain_strips_www_and_rejects_bad_urls():
    assert scope_domain("https://www.saramin.co.kr/zf_user") == "saramin.co.kr"
    import pytest
    from logic_core.tools import ToolError
    with pytest.raises(ToolError):
        scope_domain("javascript:alert(1)")


def test_llm_sends_allowed_domains_only_when_scoped():
    client = FakeClient(resp(CITED), resp(CITED))
    llm, _ = make_llm(client)
    domains = ["jobkorea.co.kr"]
    llm.search_domains = lambda: domains
    llm.chat("sys", [], [])
    assert client.requests[0]["tools"][0]["allowed_domains"] == ["jobkorea.co.kr"]
    domains.clear()
    llm.chat("sys", [], [])
    assert "allowed_domains" not in client.requests[1]["tools"][0]


def test_scope_resets_every_answer(tmp_path):
    class LLM:
        def chat(self, system, messages, tools, allow_tools=True):
            return LLMResponse('{"subtitle": "네."}')
    core = LogicCore(LLM(), data_dir=tmp_path)
    core.search_scope = SearchScope()
    core.search_scope.domains = ["old.com"]
    core.talk("안녕")
    assert core.search_scope.domains == []


def test_history_blocks_drop_unanswered_search_and_response_only_fields():
    from logic_core.core import history_blocks
    content = [
        {"type": "text", "text": "확인해 볼게요.", "citations": None},
        {"type": "text", "text": "  "},
        {"type": "server_tool_use", "id": "srv_9", "name": "web_search", "input": {"query": "삼성전자"},
         "caller": {"type": "direct"}},                                   # 결과 없이 남은 검색 → 뺌
        {"type": "tool_use", "id": "t1", "name": "limit_search_sites", "input": {"sites": []}, "caller": {"x": 1}},
        {"type": "server_tool_use", "id": "srv_1", "name": "web_search", "input": {"query": "q"}},
        {"type": "web_search_tool_result", "tool_use_id": "srv_1",
         "content": [{"type": "web_search_result", "url": "u", "title": "t", "encrypted_content": "e", "page_age": None,
                      "extra": 1}]},
    ]
    out = history_blocks(content)
    assert [b["type"] for b in out] == ["text", "tool_use", "server_tool_use", "web_search_tool_result"]
    assert out[1] == {"type": "tool_use", "id": "t1", "name": "limit_search_sites", "input": {"sites": []}}
    assert out[3]["content"] == [{"type": "web_search_result", "url": "u", "title": "t", "encrypted_content": "e"}]


def test_tool_round_resends_clean_history(tmp_path):
    from logic_core.core import ToolCall
    calls = []

    class LLM:
        def chat(self, system, messages, tools, allow_tools=True):
            calls.append([dict(m) for m in messages])
            if len(calls) == 1:
                return LLMResponse("", tool_calls=[ToolCall("t1", "get_weather", {})], content=[
                    {"type": "server_tool_use", "id": "srv_9", "name": "web_search", "input": {"query": "q"}},
                    {"type": "tool_use", "id": "t1", "name": "get_weather", "input": {}}])
            return LLMResponse('{"subtitle": "맑아요."}')

    from logic_core.tools import Tool, ToolRegistry
    reg = ToolRegistry()
    reg.register(Tool("get_weather", "날씨", {"type": "object"}, lambda a: "맑음", "free"))
    LogicCore(LLM(), tools=reg, data_dir=tmp_path).talk("날씨")
    assert [b["type"] for b in calls[1][-2]["content"]] == ["tool_use"]


# ── AI 검색 접근을 막은 사이트 (네이버·다음 등) ──
def test_blocked_domain_is_dropped_and_retried():
    err = Exception("400 invalid_request_error: The following domains are not accessible to our user agent: naver.com")
    client = FakeClient(resp(CITED), fail_first=err)
    llm, _ = make_llm(client)
    scope = SearchScope()
    scope.domains = ["naver.com", "daum.net"]
    llm.search_domains = lambda: scope.domains
    llm.on_domains_blocked = scope.mark_unreachable
    out = llm.chat("sys", [], [])
    assert out.text == "직원 30명 규모"
    assert client.requests[1]["tools"][0]["allowed_domains"] == ["daum.net"]
    assert "naver.com" in client.requests[1]["system"][-1]["text"] if isinstance(client.requests[1]["system"], list) \
        else "naver.com" in client.requests[1]["system"]
    assert scope.domains == ["daum.net"] and "naver.com" in scope.unreachable


def test_all_blocked_retries_without_search_and_tells_model():
    err = Exception("400: The following domains are not accessible: naver.com, daum.net")
    client = FakeClient(resp(CITED), fail_first=err)
    llm, _ = make_llm(client)
    scope = SearchScope()
    scope.domains = ["naver.com", "daum.net"]
    llm.search_domains = lambda: scope.domains
    llm.on_domains_blocked = scope.mark_unreachable
    llm.chat("sys", [], [])
    assert "tools" not in client.requests[1]
    assert scope.domains == []


def test_scope_tool_skips_known_unreachable_sites():
    scope = SearchScope()
    scope.unreachable = {"naver.com"}
    reg = ToolRegistry()
    reg.register(make_limit_sites_tool(scope, lambda p: [x["url"] for x in p], lambda: True))
    r = reg.execute("limit_search_sites", {"sites": [{"name": "네이버", "url": "https://www.naver.com/"},
                                                     {"name": "잡코리아", "url": "https://www.jobkorea.co.kr/"}]},
                    lambda m: False, lambda m: None)
    assert scope.domains == ["jobkorea.co.kr"] and "naver.com" in r.content
    r = reg.execute("limit_search_sites", {"sites": [{"name": "네이버", "url": "https://www.naver.com/"}]},
                    lambda m: False, lambda m: None)
    assert "search_web" in r.content
