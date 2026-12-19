"""suggest_connection: 막혔을 때 연결 제안."""

from logic_core.abilities.connect import TOOL_NAME, make_suggest_connection_tool


def make(configured=None):
    offers = []
    tool = make_suggest_connection_tool(lambda pid, reason, resume: offers.append((pid, reason, resume)),
                                        lambda pid: (configured or {}).get(pid))
    return tool, offers


def test_offer_is_handed_to_app_and_claude_is_told_to_keep_it_short():
    tool, offers = make()
    result = tool.func({"service": "github", "reason": "이슈 목록을 보려고"})
    assert offers == [("github", "이슈 목록을 보려고", True)]
    assert "GitHub에 연결하면 할 수 있어요" in result and "이어서" in result and "과정 이야기" in result
    assert tool.name == TOOL_NAME and tool.permission == "free"


def test_already_configured_service_is_not_offered_again():
    tool, offers = make({"notion": "notion"})
    result = tool.func({"service": "notion"})
    assert offers == [] and "이미 'notion'" in result and "다시 연결" in result


def test_unknown_service():
    tool, offers = make()
    assert "모르는 서비스" in tool.func({"service": "slack"}) and offers == []


def test_schema_lists_all_presets():
    tool, _ = make()
    assert tool.input_schema["properties"]["service"]["enum"] == ["folder", "github", "notion"]
    assert "mcp_" in tool.description and "부르지 않는다" in tool.description


def test_reason_is_trimmed():
    tool, offers = make()
    tool.func({"service": "folder", "reason": "가" * 500})
    assert len(offers[0][1]) == 200


def test_connect_only_request_does_not_resume():
    tool, offers = make()
    result = tool.func({"service": "notion", "resume": False})
    assert offers == [("notion", "", False)] and "이어서" not in result


def test_folder_already_connected_still_offers_adding_a_folder():
    tool, offers = make({"folder": "filesystem"})
    result = tool.func({"service": "folder", "reason": "다운로드 폴더를 보려고"})
    assert offers == [("folder", "다운로드 폴더를 보려고", True)]
    assert "추가하면" in result and "이미 'filesystem'" not in result


def test_description_allows_folder_even_with_file_tools():
    from logic_core.abilities.connect import make_suggest_connection_tool
    tool = make_suggest_connection_tool(lambda *a: None, lambda pid: None)
    assert "folder는 예외" in tool.description and "list_allowed_directories" in tool.description


def test_folder_already_allowed_is_not_offered_again():
    offers = []
    tool = make_suggest_connection_tool(lambda *a: offers.append(a), lambda pid: "filesystem",
                                        lambda: ["E:\\Workplace\\bangboo", "C:\\Users\\User\\Downloads"])
    for wanted in ("C:\\Users\\User\\Downloads", "C:\\Users\\Downloads", "다운로드", "C:\\Users\\User\\Downloads\\문서"):
        result = tool.func({"service": "folder", "folder": wanted})
        assert "이미 허용돼 있어요" in result and "Downloads" in result
    assert offers == []
    tool.func({"service": "folder", "folder": "바탕화면"})
    assert len(offers) == 1                                    # 정말 없는 폴더면 제안
