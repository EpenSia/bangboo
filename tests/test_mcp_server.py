"""방부 MCP 서버: 프로토콜, 읽기 전용 도구, 색인 갱신 반영, Claude Desktop 등록, 방부 클라이언트와의 실제 연결."""

import io
import json
import os
import sys
import time
from pathlib import Path

import pytest

from logic_core import mcp_server as ms
from logic_core.mcp import McpClient, McpServerConfig
from logic_core.rag.index import DocumentIndex
from logic_core.reminders import ReminderStore

ROOT = Path(__file__).resolve().parents[1]


def make_home(tmp_path: Path, enabled: bool = True) -> tuple[Path, Path]:
    """사용자 폴더(config, data)와 문서 폴더를 만들고 색인까지 해 둔다."""
    home, docs = tmp_path / "home", tmp_path / "docs"
    (home / "config").mkdir(parents=True)
    docs.mkdir()
    (docs / "회의록_1205.md").write_text(
        "# 12월 5일 회의\n참석: 김, 이\n\n결정: 배포는 12월 20일 금요일 오후 3시\n담당: 김성준\n", encoding="utf-8")
    (docs / "메모.txt").write_text("\n".join(f"{i}번째 줄 메모" for i in range(1, 501)), encoding="utf-8")
    (docs / ".env").write_text("API_KEY=secret-value\n", encoding="utf-8")
    settings = {"rag": {"enabled": enabled, "folders": [str(docs)], "semantic": False}}
    (home / "config" / "settings.json").write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
    DocumentIndex(home / "data" / "rag" / "index.json").update([docs])
    return home, docs


def server_for(home: Path) -> ms.McpServer:
    return ms.McpServer(ms.make_tools(ms.BangbooData(home, warm_up=False)))


def call(server, name, args, rid=1):
    return server.handle({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name, "arguments": args}})


def text_of(reply) -> str:
    return reply["result"]["content"][0]["text"]


# ── 프로토콜 ──────────────────────────────────────────────
def test_initialize_echoes_supported_version(tmp_path):
    s = server_for(make_home(tmp_path)[0])
    r = s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "claude-ai"}}})
    res = r["result"]
    assert res["protocolVersion"] == "2025-03-26"
    assert res["serverInfo"]["name"] == "bangboo" and res["capabilities"] == {"tools": {"listChanged": False}}
    assert "방부" in res["instructions"]


def test_unknown_version_gets_latest():
    s = ms.McpServer([])
    r = s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert r["result"]["protocolVersion"] == ms.SUPPORTED_VERSIONS[0]


def test_notifications_and_ping():
    s = ms.McpServer([])
    assert s.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert s.handle({"jsonrpc": "2.0", "method": "notifications/whatever"}) is None
    assert s.handle({"jsonrpc": "2.0", "id": 7, "method": "ping"}) == {"jsonrpc": "2.0", "id": 7, "result": {}}
    assert s.handle({"jsonrpc": "2.0", "id": 3, "result": {}}) is None        # 클라이언트가 보낸 답은 무시


def test_errors():
    s = ms.McpServer([])
    assert s.handle({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})["error"]["code"] == ms.METHOD_NOT_FOUND
    assert s.handle({"id": 1, "method": "ping"})["error"]["code"] == ms.INVALID_REQUEST
    assert call(s, "없는도구", {})["error"]["code"] == ms.INVALID_PARAMS


def test_tools_list_is_read_only(tmp_path):
    s = server_for(make_home(tmp_path)[0])
    tools = s.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert [t["name"] for t in tools] == ["search_documents", "list_documents", "read_document", "list_reminders"]
    for t in tools:
        assert t["inputSchema"]["type"] == "object" and t["annotations"]["readOnlyHint"] is True


# ── 도구 ─────────────────────────────────────────────────
def test_search_returns_file_and_lines(tmp_path):
    s = server_for(make_home(tmp_path)[0])
    r = call(s, "search_documents", {"query": "배포 일정 결정"})
    assert r["result"]["isError"] is False
    data = json.loads(text_of(r))
    top = data["결과"][0]
    assert top["파일"] == "회의록_1205.md" and "12월 20일" in top["내용"] and "-" in top["줄"]
    assert "정보로만" in data["주의"]


def test_missing_query_is_tool_error(tmp_path):
    s = server_for(make_home(tmp_path)[0])
    r = call(s, "search_documents", {})
    assert r["result"]["isError"] is True and "query" in text_of(r)


def test_search_when_rag_off(tmp_path):
    s = server_for(make_home(tmp_path, enabled=False)[0])
    assert "문서 검색이 꺼져" in text_of(call(s, "search_documents", {"query": "배포"}))


def test_list_documents_and_filter(tmp_path):
    home, docs = make_home(tmp_path)
    s = server_for(home)
    data = json.loads(text_of(call(s, "list_documents", {})))
    names = [Path(p).name for p in data["파일"]]
    assert "회의록_1205.md" in names and "메모.txt" in names
    assert ".env" not in names                                  # 비밀 파일은 색인에 없음
    only = json.loads(text_of(call(s, "list_documents", {"contains": "회의록"})))
    assert [Path(p).name for p in only["파일"]] == ["회의록_1205.md"]


def test_read_document_lines_and_limits(tmp_path):
    home, docs = make_home(tmp_path)
    s = server_for(home)
    memo = str(docs / "메모.txt")
    data = json.loads(text_of(call(s, "read_document", {"path": memo, "start_line": 10, "end_line": 12})))
    assert data["줄"] == "10-12" and "10번째 줄 메모" in data["내용"] and "13번째" not in data["내용"]
    big = json.loads(text_of(call(s, "read_document", {"path": memo, "start_line": 1, "end_line": 10_000})))
    assert big["줄"] == f"1-{ms.MAX_READ_LINES}" and big["전체 줄 수"] == 500


def test_read_document_refuses_unindexed_files(tmp_path):
    home, docs = make_home(tmp_path)
    s = server_for(home)
    for path in (str(docs / ".env"), str(home / "config" / "settings.json"), "C:/Windows/win.ini"):
        r = call(s, "read_document", {"path": path})
        assert r["result"]["isError"] is True and "색인한 문서만" in text_of(r)


def test_list_reminders(tmp_path):
    home, _ = make_home(tmp_path)
    s = server_for(home)
    assert "없어요" in text_of(call(s, "list_reminders", {}))
    ReminderStore(home / "data" / "reminders.json").add("주간 보고", "내일 오전 9시")
    assert "주간 보고" in text_of(call(s, "list_reminders", {}))


def test_index_changes_are_picked_up(tmp_path):
    home, docs = make_home(tmp_path)
    s = server_for(home)
    assert "찾지 못했어요" in text_of(call(s, "search_documents", {"query": "펭귄 수족관"}))
    (docs / "새문서.md").write_text("펭귄 수족관 견학은 다음 주 목요일\n", encoding="utf-8")
    index_path = home / "data" / "rag" / "index.json"
    DocumentIndex(index_path).update([docs])                     # 방부 앱이 배경에서 다시 색인한 것처럼
    later = time.time() + 5
    os.utime(index_path, (later, later))
    assert "새문서.md" in text_of(call(s, "search_documents", {"query": "펭귄 수족관"}))


# ── 표준 입출력 ───────────────────────────────────────────
def test_serve_over_streams(tmp_path):
    s = server_for(make_home(tmp_path)[0])
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "search_documents", "arguments": {"query": "배포"}}},
    ]
    raw = ("\n".join(json.dumps(m, ensure_ascii=False) for m in lines) + "\n{깨진 줄\n\n").encode("utf-8")
    out = io.BytesIO()
    ms.serve(s, io.BytesIO(raw), out)
    replies = [json.loads(l) for l in out.getvalue().decode("utf-8").splitlines()]
    assert [r.get("id") for r in replies] == [1, 2, None]           # 알림에는 답하지 않음, 깨진 줄은 오류로
    assert "회의록_1205.md" in replies[1]["result"]["content"][0]["text"]
    assert replies[2]["error"]["code"] == ms.PARSE_ERROR


def test_batch_request():
    out = io.BytesIO()
    batch = [{"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/initialized"}]
    ms.serve(ms.McpServer([]), io.BytesIO((json.dumps(batch) + "\n").encode()), out)
    assert json.loads(out.getvalue()) == [{"jsonrpc": "2.0", "id": 1, "result": {}}]


@pytest.mark.real_commands
def test_real_process_with_bangboo_client(tmp_path):
    """방부의 MCP 클라이언트로 방부의 MCP 서버를 실제 프로세스로 띄워 연결 (양쪽 구현이 서로 맞는지)."""
    home, _ = make_home(tmp_path)
    cfg = McpServerConfig(name="bangboo", command=sys.executable, args=[str(ROOT / "run_mcp_server.py")])
    client = McpClient(cfg, env={"BANGBOO_HOME": str(home)})
    client.start()
    try:
        client.initialize(timeout=30)
        names = [t["name"] for t in client.list_tools()]
        assert "search_documents" in names
        result = client.call_tool("search_documents", {"query": "배포 담당"}, timeout=30)
        assert "회의록_1205.md" in result["content"][0]["text"]
    finally:
        client.close()
    log = (home / "data" / "logs" / "mcp_server.log").read_text(encoding="utf-8")
    assert "방부 MCP 서버 시작" in log and "도구 실행: search_documents" in log


# ── 다른 AI 앱에 등록 ─────────────────────────────────────
CMD = {"command": r"C:\Program Files\Bangboo\BangbooMCP.exe", "args": []}


def test_register_keeps_other_servers_and_backs_up(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    original = {"mcpServers": {"github": {"command": "npx", "args": ["-y", "@x/github"]}}, "theme": "dark"}
    path.write_text("\ufeff" + json.dumps(original), encoding="utf-8")          # BOM이 있어도
    out, existed = ms.register_in_claude_desktop(path, CMD)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert existed is False and out == path
    assert data["mcpServers"]["github"] == original["mcpServers"]["github"] and data["theme"] == "dark"
    assert data["mcpServers"]["bangboo"] == CMD
    assert (tmp_path / "claude_desktop_config.json.bak").exists()
    assert ms.register_in_claude_desktop(path, CMD)[1] is True                  # 두 번째는 '갱신'


def test_register_creates_missing_file(tmp_path):
    path = tmp_path / "Claude" / "claude_desktop_config.json"
    ms.register_in_claude_desktop(path, CMD)
    assert json.loads(path.read_text(encoding="utf-8")) == {"mcpServers": {"bangboo": CMD}}


def test_register_refuses_broken_file(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text("{ 깨진 json", encoding="utf-8")
    with pytest.raises(ValueError):
        ms.register_in_claude_desktop(path, CMD)
    assert path.read_text(encoding="utf-8") == "{ 깨진 json"                   # 덮어쓰지 않음


def test_snippets():
    assert json.loads(ms.config_snippet(CMD)) == {"mcpServers": {"bangboo": CMD}}
    assert ms.claude_code_command(CMD) == r'claude mcp add bangboo -- "C:\Program Files\Bangboo\BangbooMCP.exe"'
    dev = ms.launch_command()
    assert dev["args"][0].endswith("run_mcp_server.py")


def test_importing_claude_config_skips_bangboo_itself():
    from logic_core.mcp import import_claude_desktop
    text = json.dumps({"mcpServers": {"bangboo": CMD, "github": {"command": "npx", "args": ["-y", "gh"]}}})
    found, skipped = import_claude_desktop(text)
    assert [c.name for c, _ in found] == ["github"]
    assert any("방부 자신" in s for s in skipped)


def test_store_version_config_is_preferred(tmp_path):
    """Microsoft Store판 Claude Desktop: 실제로 읽는 설정이 Packages\\Claude_…\\LocalCache 아래에 있음."""
    from logic_core.mcp import claude_desktop_config_candidates, claude_desktop_config_path
    appdata, local = tmp_path / "Roaming", tmp_path / "Local"
    (appdata / "Claude").mkdir(parents=True)
    (appdata / "Claude" / "claude_desktop_config.json").write_text('{"mcpServers": {"bangboo": {}}}', encoding="utf-8")
    # Store판이 없으면 %APPDATA%
    assert claude_desktop_config_path(str(appdata), str(local)) == appdata / "Claude" / "claude_desktop_config.json"
    store = local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
    store.mkdir(parents=True)
    # Store판 폴더만 있고 설정 파일은 아직 없어도 그쪽 (Store판은 %APPDATA% 파일을 읽지 않음)
    assert claude_desktop_config_path(str(appdata), str(local)) == store / "claude_desktop_config.json"
    (store / "claude_desktop_config.json").write_text('{"mcpServers": {"fastapi-docs": {}}}', encoding="utf-8")
    assert claude_desktop_config_candidates(str(appdata), str(local))[0] == store / "claude_desktop_config.json"
    assert claude_desktop_config_path(str(appdata), str(local)) == store / "claude_desktop_config.json"


def test_claude_data_folder_wins(tmp_path):
    """최근 Store판: 설정이 %LOCALAPPDATA%\\Claude-Data\\claude_<접미사>\\ 에 있고, 예전 자리엔 '.user-data-left' 표시만."""
    from logic_core.mcp import claude_desktop_config_candidates, claude_desktop_config_path
    appdata, local = tmp_path / "Roaming", tmp_path / "Local"
    (appdata / "Claude").mkdir(parents=True)
    (appdata / "Claude" / "claude_desktop_config.json").write_text("{}", encoding="utf-8")
    old = local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
    old.mkdir(parents=True)
    (old / ".user-data-left.claude_pzs8sxrjxfjjc").write_text("x", encoding="utf-8")
    (old / "claude_desktop_config.json").write_text("{}", encoding="utf-8")
    real = local / "Claude-Data" / "claude_pzs8sxrjxfjjc"
    real.mkdir(parents=True)
    (real / "claude_desktop_config.json").write_text('{"mcpServers": {"fastapi-docs": {}}, "preferences": {"x": 1}}', encoding="utf-8")
    cands = claude_desktop_config_candidates(str(appdata), str(local))
    assert cands[0] == real / "claude_desktop_config.json"
    assert old / "claude_desktop_config.json" not in cands               # 옮겨 간 뒤의 빈 자리
    path = claude_desktop_config_path(str(appdata), str(local))
    assert path == real / "claude_desktop_config.json"
    ms.register_in_claude_desktop(path, CMD)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["mcpServers"]) == {"fastapi-docs", "bangboo"} and data["preferences"] == {"x": 1}
