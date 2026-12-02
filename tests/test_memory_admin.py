"""기억 관리 탭 로직, '그거 잊어줘' 도구, 휘발성 대화 기록."""

from datetime import datetime, timedelta

import pytest

from desktop.ui_logic import TAB_MEMORY, settings_target, wants_chat_log
from logic_core.chatlog import MAX_TEXT, ChatLog
from logic_core.memory import BangbooMemory
from logic_core.memory_admin import MemoryEditor, make_forget_tool
from logic_core.tools import ToolError

NOW = datetime(2026, 12, 3, 9, 0)


@pytest.fixture
def mem():
    m = BangbooMemory()
    m.facts.set("이름", "민준", NOW - timedelta(days=3))
    m.facts.set("근황", "이직 준비 중", NOW - timedelta(days=1))
    m.facts.set("좋아하는 것", "커피, 액션 게임", NOW)
    m.episodes.add("주인이 자격증 시험에 합격했다", 5, NOW - timedelta(days=10))
    m.episodes.add("주인이 새 키보드를 샀다", 2, NOW - timedelta(days=2))
    m.short.add("user", "안녕")
    m.short.add("assistant", "안녕하세요")
    return m


@pytest.fixture
def editor(mem, tmp_path):
    return MemoryEditor(lambda: mem, tmp_path / "memory", now=lambda: NOW)


def reload(tmp_path):
    return BangbooMemory.load(tmp_path / "memory")


def test_lists_and_search(editor):
    assert [r.key for r in editor.facts()] == ["이름", "근황", "좋아하는 것"]
    assert editor.facts()[0].updated_at == "2026-11-30 09:00"
    eps = editor.episodes()
    assert eps[0].text == "주인이 새 키보드를 샀다"            # 최근 것부터
    assert [r.key for r in editor.facts("이직")] == ["근황"]
    assert [r.text for r in editor.episodes("키보드")] == ["주인이 새 키보드를 샀다"]
    assert editor.counts() == (3, 2)


def test_fact_add_edit_rename_delete_saves(editor, tmp_path):
    editor.save_fact("회사", "판교 스타트업")
    editor.save_fact("근무지", "판교", old_key="회사")
    keys = [r.key for r in editor.facts()]
    assert "회사" not in keys and keys[-1] == "근무지"
    editor.save_fact("이름", "민준 (닉네임 MJ)", old_key="이름")
    assert [r.key for r in editor.facts()][0] == "이름"          # 순서 유지
    editor.delete_fact("근황")
    loaded = reload(tmp_path)
    assert loaded.facts.get("근무지") == "판교" and loaded.facts.get("근황") is None
    assert loaded.facts.get("이름") == "민준 (닉네임 MJ)"


@pytest.mark.parametrize("key, value, msg", [
    ("", "값", "모두"), ("키", "  ", "모두"), ("가" * 31, "값", "30글자"), ("키", "가" * 301, "300글자"),
])
def test_fact_validation(editor, key, value, msg):
    with pytest.raises(ValueError, match=msg):
        editor.save_fact(key, value)


def test_fact_duplicate_key(editor):
    with pytest.raises(ValueError, match="이미 있어요"):
        editor.save_fact("이름", "철수")
    with pytest.raises(ValueError, match="이미 있어요"):
        editor.save_fact("이름", "x", old_key="근황")


def test_episode_add_update_delete(editor, tmp_path):
    editor.add_episode("주인이 면접을 봤다", 4)
    new = editor.episodes()[0]
    assert new.text == "주인이 면접을 봤다" and new.created_at == NOW
    editor.update_episode(new.id, "주인이 1차 면접에 붙었다", 9)
    row = editor.episodes()[0]
    assert row.text == "주인이 1차 면접에 붙었다" and row.importance == 5 and row.created_at == NOW
    editor.delete_episode(row.id)
    assert len(reload(tmp_path).episodes.episodes) == 2
    with pytest.raises(ValueError, match="찾지 못했어요"):
        editor.update_episode("nope", "x", 3)
    with pytest.raises(ValueError):
        editor.add_episode("   ")


def test_manual_episode_is_not_merged(editor):
    editor.add_episode("주인이 자격증 시험에 합격했다고 했다", 3)      # 비슷해도 직접 넣은 건 따로
    assert editor.counts() == (3, 3)


def test_forget_conversation_and_clear_all(editor, mem, tmp_path):
    editor.forget_conversation()
    assert mem.short.to_messages() == [] and editor.counts() == (3, 2)
    editor.clear_all()
    assert editor.counts() == (0, 0)
    loaded = reload(tmp_path)
    assert loaded.facts.facts == {} and loaded.episodes.episodes == []


def test_find_and_forget(editor, mem, tmp_path):
    facts, eps = editor.find("이직")
    assert [r.key for r in facts] == ["근황"] and eps == []
    facts, eps = editor.find("근황 기억 지워줘")                     # 항목 이름이 말 안에 있으면
    assert [r.key for r in facts] == ["근황"]
    facts, eps = editor.find("자격증 시험")
    assert [r.text for r in eps] == ["주인이 자격증 시험에 합격했다"]
    assert editor.find("") == ([], []) and editor.find("우주선") == ([], [])
    editor.forget("키보드")
    assert editor.counts() == (3, 1) and mem.short.to_messages() == []
    assert len(reload(tmp_path).episodes.episodes) == 1


def test_forget_tool(editor):
    changed = []
    tool = make_forget_tool(editor, on_change=lambda: changed.append(1))
    assert tool.permission == "approve"
    action = tool.action_text({"query": "이직"})
    assert "근황: 이직 준비 중" in action and "되돌릴 수 없어요" in action
    assert "찾아봤는데 없어요" in tool.action_text({"query": "우주선"})
    out = tool.func({"query": "이직"})
    assert "1개를 지웠어요" in out and "remember에는" in out and changed == [1]
    assert "관련된 기억이 없어요" in tool.func({"query": "이직"})
    with pytest.raises(ToolError):
        tool.func({"query": " "})


def test_editor_follows_current_memory(tmp_path):
    box = {"m": BangbooMemory()}
    editor = MemoryEditor(lambda: box["m"], tmp_path / "memory", now=lambda: NOW)
    editor.save_fact("a", "1")
    box["m"] = BangbooMemory()                 # 키를 바꿔서 core가 새로 만들어져도
    editor.save_fact("b", "2")
    assert [r.key for r in editor.facts()] == ["b"]


# ── 대화 기록 ─────────────────────────────────────────────
def test_chatlog_basic():
    t = [NOW]
    log = ChatLog(now=lambda: t[0], max_entries=3)
    seen = []
    log.listeners.append(seen.append)
    assert log.add("user", "  ") is None
    log.add("user", "안녕 <b>")
    log.add("bangboo", "반가워요\n두 줄")
    log.add("weird", "모르는 종류")
    log.add("tool", "날씨 확인")
    assert len(log) == 3 and [e.kind for e in log.entries()] == ["bangboo", "notice", "tool"]
    assert len(seen) == 4
    html = log.to_html(name="냥부")
    assert "냥부" in html and "<br>" in html and "&lt;b&gt;" not in html   # 첫 줄은 밀려남
    assert "[09:00:00] 냥부: 반가워요" in log.to_text("냥부")
    assert [e.text for e in log.entries("날씨")] == ["날씨 확인"]
    assert "찾는 말이 없어요" in log.to_html("없는말")
    log.clear()
    assert len(log) == 0 and "끄면 사라져요" in log.to_html()


def test_chatlog_escapes_and_cuts():
    log = ChatLog(now=lambda: NOW)
    log.add("user", "<script>x</script>")
    assert "<script>" not in log.to_html() and "&lt;script&gt;" in log.to_html()
    e = log.add("bangboo", "가" * (MAX_TEXT + 10))
    assert len(e.text) == MAX_TEXT + 1 and e.text.endswith("…")


def test_listener_errors_do_not_break_log():
    log = ChatLog(now=lambda: NOW)
    log.listeners.append(lambda e: 1 / 0)
    assert log.add("user", "괜찮아") is not None and len(log) == 1


# ── 말로 열기 ─────────────────────────────────────────────
@pytest.mark.parametrize("text", ["기억 관리 열어줘", "기억 목록 보여줘", "/memory", "/기억"])
def test_memory_tab_phrases(text):
    assert settings_target(text) == TAB_MEMORY


@pytest.mark.parametrize("text", ["내 기억 지워줘", "뭐 기억하고 있어?", "이직 얘기 잊어줘"])
def test_memory_questions_go_to_llm(text):
    assert settings_target(text) is None


@pytest.mark.parametrize("text, ok", [
    ("/log", True), ("/대화", True), ("대화 기록 보여줘", True), ("대화 로그 좀 열어줘", True),
    ("채팅 내역 띄워줘", True), ("대화 기록 지워", False), ("오늘 무슨 대화했지?", False),
])
def test_wants_chat_log(text, ok):
    assert wants_chat_log(text) is ok


def test_notify_tool_with_empty_action_text_is_silent():
    from logic_core.tools import Tool, ToolRegistry
    reg = ToolRegistry()
    reg.register(Tool("quiet", "", {"type": "object"}, lambda a: "ok", "notify", describe_action=lambda a: ""))
    notes = []
    assert reg.execute("quiet", {}, lambda m: True, notes.append).content == "ok"
    assert notes == []


# ── 신뢰성: 프롬프트에 안 보이는 기억도 찾기 ─────────────
def test_search_memory_finds_manual_episode_not_in_prompt(editor, mem):
    from logic_core.memory_admin import make_search_memory_tool
    editor.add_episode("내 생일은 12월 8일이야", 5)               # 기억 탭에서 직접 넣은 것
    assert "생일" not in mem.to_prompt("근황 잊어줘", now=NOW)      # 이 말로는 프롬프트에 안 떠오름
    tool = make_search_memory_tool(editor)
    assert tool.permission == "free"
    out = tool.func({"query": "생일"})
    assert "12월 8일" in out and "지어낸 것" in out
    everything = tool.func({"query": "전부"})
    assert "12월 8일" in everything and "근황: 이직 준비 중" in everything and "키보드" in everything
    assert "관련된 기억은 없어요" in tool.func({"query": "우주선"})


def test_search_memory_empty_store(tmp_path):
    from logic_core.memory_admin import make_search_memory_tool
    editor = MemoryEditor(lambda: BangbooMemory(), tmp_path / "m", now=lambda: NOW)
    assert "하나도 없어요" in make_search_memory_tool(editor).func({})


def test_forget_manual_episode(editor):
    editor.add_episode("내 생일은 12월 8일이야", 5)
    facts, eps = editor.forget("생일")
    assert [r.text for r in eps] == ["내 생일은 12월 8일이야"] and facts == []


def test_forget_tool_skips_approval_when_nothing_matches(editor):
    from logic_core.tools import ToolRegistry
    reg = ToolRegistry()
    reg.register(make_forget_tool(editor))
    asked = []
    out = reg.execute("forget_memory", {"query": "우주선"}, lambda m: asked.append(m) or True, lambda m: None)
    assert asked == [] and "관련된 기억이 없어요" in out.content
    out = reg.execute("forget_memory", {"query": "이직"}, lambda m: asked.append(m) or False, lambda m: None)
    assert len(asked) == 1 and "허락하지 않아서" in out.content and editor.counts()[0] == 3


def test_core_rules_warn_about_partial_memory():
    from logic_core.core import TOOL_RULES
    assert "search_memory" in TOOL_RULES and "지어낸 것" in TOOL_RULES
