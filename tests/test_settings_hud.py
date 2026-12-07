from desktop import settings_hud as hud
from desktop.ui_logic import (
    TAB_API, TAB_APPEARANCE, TAB_APPS, TAB_CHARACTER, TAB_CLEANUP, TAB_GENERAL, TAB_HOTKEY, TAB_LISTEN, TAB_MCP,
    TAB_MEMORY, TAB_RAG, TAB_SECURITY, TAB_VOICE, TAB_WEB,
)
from logic_core.mcp import McpServerConfig
from logic_core.settings import Settings

ALL_TABS = [TAB_GENERAL, TAB_API, TAB_CHARACTER, TAB_VOICE, TAB_LISTEN, TAB_APPEARANCE, TAB_APPS, TAB_WEB,
            TAB_SECURITY, TAB_CLEANUP, TAB_RAG, TAB_MCP, TAB_HOTKEY, TAB_MEMORY]


def test_every_tab_has_code_and_tip():
    for i, tab in enumerate(ALL_TABS):
        code = hud.nav_code(tab, i)
        assert code.endswith(f"// {i + 1:02d}") and code.split(" //")[0].isascii()
        assert hud.nav_tip(tab) and hud.nav_accent(i) in hud.ACCENTS


def test_unknown_tab_falls_back():
    assert hud.nav_code("새 탭", 0) == "새 탭 // 01"
    assert hud.nav_tip("새 탭") == "웅나?"


def test_status_tiles_follow_settings(tmp_path):
    s = Settings(path=tmp_path / "s.json")
    tiles = hud.status_tiles(s, has_key=False)
    assert [t.code for t in tiles] == ["KEY", "VOICE", "MIC", "MCP", "DOCS", "HOTKEY"]
    assert not any(t.on for t in tiles) and hud.tiles_score(tiles) == "0 / 6"
    s.tts.enabled = True
    s.hotkeys.enabled = True
    tiles = hud.status_tiles(s, has_key=True)
    assert hud.tiles_score(tiles) == "3 / 6"
    assert next(t for t in tiles if t.code == "KEY").detail == "READY"


def test_status_tiles_only_for_existing_tabs(tmp_path):
    s = Settings(path=tmp_path / "s.json")
    tiles = hud.status_tiles(s, True, tabs=[TAB_API, TAB_HOTKEY])
    assert [t.tab for t in tiles] == [TAB_API, TAB_HOTKEY]


def test_ticker_messages(tmp_path):
    s = Settings(path=tmp_path / "s.json")
    msgs = hud.ticker_messages(s, has_key=False, calls=3, cost=0.0612)
    texts = " ".join(t for t, _ in msgs)
    assert "API 키" in texts and "3번 호출" in texts and "$0.06" in texts
    assert all(color in ("lime", "orange", "cyan", "pink", "cream") for _, color in msgs)
    s.general.budget_usd = 5
    assert any("월 예산" in t for t, _ in hud.ticker_messages(s, True, 0, None))


def test_mcp_tile_counts_servers(tmp_path):
    s = Settings(path=tmp_path / "s.json")
    s.mcp.servers = [McpServerConfig(name="files", command="npx")]
    tile = next(t for t in hud.status_tiles(s, True) if t.code == "MCP")
    assert tile.on and tile.detail == "1개"
