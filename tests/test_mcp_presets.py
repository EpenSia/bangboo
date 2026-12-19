"""쉬운 MCP 연결 프리셋: 실행 방법 고르기, 설정 만들기, 빠진 입력, 이미 등록된 서버 알아보기."""

from logic_core.mcp import McpServerConfig
from logic_core.mcp_presets import (
    PRESETS, available_runner, build_config, configured, describe_for_tool, find, missing_inputs, picked_runner,
    unique_name,
)


def which_only(*programs):
    return lambda name: f"C:\\bin\\{name}.exe" if name in programs else None


def test_presets_are_official_and_complete():
    assert [p.id for p in PRESETS] == ["folder", "github", "notion"]
    for p in PRESETS:
        assert p.runners and p.install_url.startswith("https://") and p.signature and p.examples
    assert find("github").secret.key == "GITHUB_PERSONAL_ACCESS_TOKEN"
    assert find("notion").secret.key == "NOTION_TOKEN"
    assert find("nope") is None


def test_runner_prefers_first_available():
    gh = find("github")
    assert available_runner(gh, which_only("docker")).program == "docker"
    assert available_runner(gh, which_only("docker", "github-mcp-server")).program == "github-mcp-server"
    assert available_runner(gh, which_only()) is None
    assert available_runner(find("notion"), which_only("npx")).program == "npx"


def test_folder_config_fills_path_and_asks_every_time(tmp_path):
    folder = find("folder")
    cfg = build_config(folder, available_runner(folder, which_only("npx")), folder=str(tmp_path))
    assert cfg.name == "filesystem" and cfg.command == "npx"
    assert cfg.args == ["-y", "@modelcontextprotocol/server-filesystem", str(tmp_path)]
    assert cfg.permission == "approve" and cfg.env_keys == [] and cfg.enabled


def test_github_binary_and_docker_readonly(tmp_path):
    gh = find("github")
    binary = build_config(gh, available_runner(gh, which_only("github-mcp-server")), readonly=True)
    assert binary.command == "github-mcp-server" and binary.args == ["stdio", "--read-only"]
    assert binary.env_keys == ["GITHUB_PERSONAL_ACCESS_TOKEN"]
    docker = build_config(gh, available_runner(gh, which_only("docker")), readonly=True)
    assert docker.args == ["run", "-i", "--rm", "-e", "GITHUB_READ_ONLY=1", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN",
                           "ghcr.io/github/github-mcp-server"]
    writable = build_config(gh, available_runner(gh, which_only("docker")), readonly=False)
    assert "GITHUB_READ_ONLY=1" not in writable.args


def test_picked_program_uses_first_runner_args():
    gh = find("github")
    r = picked_runner(gh, r"C:\tools\github-mcp-server.exe")
    cfg = build_config(gh, r, readonly=True)
    assert cfg.command == r"C:\tools\github-mcp-server.exe" and cfg.args == ["stdio", "--read-only"]


def test_missing_inputs(tmp_path):
    folder, gh = find("folder"), find("github")
    npx = available_runner(folder, which_only("npx"))
    assert missing_inputs(folder, npx, folder=str(tmp_path)) == []
    assert missing_inputs(folder, npx, folder=str(tmp_path / "없음")) == ["폴더"]
    assert missing_inputs(folder, None, folder="") == ["실행 준비물", "폴더"]
    dock = available_runner(gh, which_only("docker"))
    assert missing_inputs(gh, dock, secret="  ") == ["GitHub 토큰"]
    assert missing_inputs(gh, dock, secret="github_pat_x") == []
    assert missing_inputs(gh, dock, has_saved_secret=True) == []


def test_unique_name():
    assert unique_name("github", set()) == "github"
    assert unique_name("github", {"github", "github-2"}) == "github-3"


def test_configured_detects_by_name_or_package():
    folder, gh, notion = find("folder"), find("github"), find("notion")
    servers = [
        McpServerConfig(name="내파일", command="npx", args=["-y", "@modelcontextprotocol/server-filesystem", "D:\\x"]),
        McpServerConfig(name="gh", command=r"C:\tools\github-mcp-server.exe", args=["stdio"]),
    ]
    assert configured(folder, servers).name == "내파일"
    assert configured(gh, servers).name == "gh"
    assert configured(notion, servers) is None
    assert configured(notion, [McpServerConfig(name="notion", command="x")]).name == "notion"


def test_tool_description_lists_ids():
    text = describe_for_tool()
    assert "folder=" in text and "github=GitHub" in text and "notion=Notion" in text


def test_split_command_typed_on_one_line(tmp_path):
    from logic_core.mcp import split_command
    assert split_command(r"npx -y @modelcontextprotocol/server-filesystem E:\Workplace\bangboo", []) == \
        ("npx", ["-y", "@modelcontextprotocol/server-filesystem", r"E:\Workplace\bangboo"])
    assert split_command('npx -y pkg "C:\\My Docs"', []) == ("npx", ["-y", "pkg", "C:\\My Docs"])
    assert split_command("npx", ["-y", "pkg"]) == ("npx", ["-y", "pkg"])          # 인자를 따로 적었으면 그대로
    assert split_command("npx -y pkg", ["x"]) == ("npx -y pkg", ["x"])
    exe = tmp_path / "Program Files" / "tool.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    assert split_command(str(exe), []) == (str(exe), [])                          # 띄어쓰기 든 실제 경로
    assert split_command(f'"{exe}"', []) == (str(exe), [])


def test_ask_phrase_matches_what_is_needed():
    from logic_core.mcp_presets import ask_phrase
    assert ask_phrase(find("folder")) == "폴더만 고르면 돼요."
    assert ask_phrase(find("github")).startswith("토큰만") and ask_phrase(find("notion")).startswith("토큰만")


def test_config_folders_and_add_folder(tmp_path):
    from logic_core.mcp_presets import add_folder, config_folders
    work, down = tmp_path / "Workplace", tmp_path / "Downloads"
    (work / "sub").mkdir(parents=True)
    down.mkdir()
    cfg = McpServerConfig(name="filesystem", command="npx",
                          args=["-y", "@modelcontextprotocol/server-filesystem", str(work)])
    assert config_folders(cfg) == [str(work)]
    more = add_folder(cfg, str(down))
    assert more.args[-1] == str(down) and config_folders(more) == [str(work), str(down)]
    assert cfg.args[-1] == str(work)                       # 원래 설정은 그대로 (새 설정을 돌려줌)
    assert add_folder(cfg, str(work)) is None               # 이미 있음
    assert add_folder(cfg, str(work / "sub")) is None       # 하위 폴더도 이미 볼 수 있음
    assert add_folder(McpServerConfig(name="x", command="other"), str(down)) is None


def test_preset_for_config_and_paths(tmp_path):
    from logic_core.mcp import McpServerConfig
    from logic_core.mcp_presets import guess_folder, preset_for_config, same_path
    gh = McpServerConfig("github-2", "C:\\tools\\github-mcp-server.exe", ["stdio", "--read-only"])
    assert preset_for_config(gh).id == "github"
    assert preset_for_config(McpServerConfig("x", "python", ["my_server.py"])) is None
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    other = tmp_path / "work"
    other.mkdir()
    assert guess_folder(str(other), home) == other                                 # 있는 경로는 그대로
    assert guess_folder(str(tmp_path / "nope" / "Downloads"), home) == home / "Downloads"   # 틀린 경로 → 내 홈의 같은 이름
    assert guess_folder(str(tmp_path / "nope" / "Nothing"), home) == home
    assert guess_folder("", home) == home
    assert same_path(str(other) + "/", str(other))


def test_connect_note_matches_behavior():
    import ast
    from pathlib import Path
    src = (Path(__file__).parents[1] / "desktop" / "mcp_wizard.py").read_text(encoding="utf-8")
    note = next(n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", "") == "CONNECT_NOTE")
    text = "".join(c.value for c in ast.walk(note) if isinstance(c, ast.Constant))
    assert "읽기만 하는 도구는 알리고 바로" in text and "허락을 받아요" in text


def test_folder_allowed():
    from logic_core.mcp_presets import folder_allowed
    allowed = ["E:\\Workplace\\bangboo", "C:\\Users\\User\\Downloads"]
    assert folder_allowed("c:\\users\\user\\downloads\\", allowed) == allowed[1]
    assert folder_allowed("E:\\Workplace\\bangboo\\docs", allowed) == allowed[0]
    assert folder_allowed("다운로드", allowed) == allowed[1]
    assert folder_allowed("C:\\Users\\User\\Desktop", allowed) is None
    assert folder_allowed("", allowed) is None


def test_catalog_cards():
    from logic_core.mcp import McpServerConfig
    from logic_core.mcp_presets import catalog_cards
    cards = catalog_cards([])
    assert [c.preset_id for c in cards][0] == "folder" and cards[0].recommended          # 추천이 맨 앞
    assert {c.preset_id for c in cards} >= {"folder", "github", "notion"}
    assert all(c.button == "연결하기" and c.button_enabled and not c.connected_as for c in cards)
    assert "다운로드 폴더 정리해줘" in cards[0].examples and "Node.js" in cards[0].note
    gh = McpServerConfig("github", "C:\\t\\github-mcp-server.exe", ["stdio"])
    fs = McpServerConfig("filesystem", "npx", ["-y", "@modelcontextprotocol/server-filesystem", "E:\\W"])
    by_id = {c.preset_id: c for c in catalog_cards([gh, fs])}
    assert (by_id["github"].button, by_id["github"].button_enabled, by_id["github"].connected_as) == ("✔ 연결됨", False, "github")
    assert (by_id["folder"].button, by_id["folder"].button_enabled) == ("폴더 더하기", True)   # 폴더는 더 더할 수 있음
    assert by_id["notion"].button == "연결하기"
