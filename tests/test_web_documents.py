"""웹 검색, 즐겨찾기 사이트, 주소 열기, 문서 작성 테스트 (실제로 브라우저·메모장을 열지 않음)."""

import json
import urllib.parse
from datetime import date

import pytest

from logic_core.abilities.documents import (
    make_document_tool, make_open_folder_tool, safe_filename, unique_path, write_document,
)
from logic_core.abilities.web import (
    DEFAULT_BOOKMARKS, browser_path_for, build_search_url, check_url, make_open_site_tool, make_open_url_tool,
    make_search_tool, resolve_bookmark, validate_bookmark,
)
from logic_core.chat import build_tools, refresh_web_tools
from logic_core.settings import Settings
from logic_core.tools import ToolError, ToolRegistry


class Recorder:
    def __init__(self):
        self.opened = []

    def __call__(self, target):
        self.opened.append(target)


def run(tool, args, approve=True):
    reg = ToolRegistry()
    reg.register(tool)
    asked = []
    result = reg.execute(tool.name, args, lambda m: asked.append(m) or approve, lambda m: None)
    return result, asked


# ── 검색 ──────────────────────────────────────────────────
def test_search_url_is_encoded():
    url = build_search_url("서울 맛집 & 카페", "naver")
    assert url.startswith("https://search.naver.com/search.naver?query=")
    assert urllib.parse.unquote(url.split("query=")[1]) == "서울 맛집 & 카페"
    assert "&" not in url.split("query=")[1]          # 검색어의 &가 주소를 깨뜨리지 않음


def test_search_tool_opens_engine_url():
    opener = Recorder()
    result, _ = run(make_search_tool(opener), {"query": "젠레스 존 제로", "engine": "youtube"})
    assert not result.is_error and "유튜브" in result.content
    assert opener.opened[0].startswith("https://www.youtube.com/results?search_query=")


def test_search_defaults_to_naver_and_needs_query():
    opener = Recorder()
    run(make_search_tool(opener), {"query": "날씨"})
    assert "search.naver.com" in opener.opened[0]
    result, _ = run(make_search_tool(opener), {"query": "  "})
    assert result.is_error


# ── 주소 검사 ─────────────────────────────────────────────
@pytest.mark.parametrize("url, expected", [
    ("https://map.kakao.com", "https://map.kakao.com"),
    ("map.kakao.com", "https://map.kakao.com"),
    ("http://example.com/a?b=1", "http://example.com/a?b=1"),
])
def test_check_url_ok(url, expected):
    assert check_url(url) == expected


@pytest.mark.parametrize("url", [
    "file:///C:/Windows/System32/cmd.exe",
    "javascript:alert(1)",
    "https://www.naver.com@evil.example",       # 앞부분만 보면 네이버처럼 보이는 속임수
    "https://localhost",
    "https://exa mple.com",
    "",
])
def test_check_url_rejects(url):
    with pytest.raises(ToolError):
        check_url(url)


# ── 즐겨찾기 ──────────────────────────────────────────────
def test_open_site_by_alias():
    opener = Recorder()
    tool = make_open_site_tool(DEFAULT_BOOKMARKS, opener)
    result, asked = run(tool, {"site": "카카오 지도"})
    assert opener.opened == ["https://map.kakao.com"] and not result.is_error
    assert asked == []                                  # 알림 등급: 허락을 묻지 않음
    assert tool.permission == "notify"


def test_open_site_unknown():
    opener = Recorder()
    result, _ = run(make_open_site_tool(DEFAULT_BOOKMARKS, opener), {"site": "수상한사이트"})
    assert result.is_error and opener.opened == []


def test_no_bookmarks_no_tool():
    assert make_open_site_tool({}, Recorder()) is None
    assert make_open_site_tool({"빈": {"url": ""}}, Recorder()) is None


def test_resolve_bookmark_ignores_case_and_spaces():
    assert resolve_bookmark("YouTube", DEFAULT_BOOKMARKS) == "유튜브"
    assert resolve_bookmark("네이버지도", DEFAULT_BOOKMARKS) == "네이버 지도"


def test_validate_bookmark():
    assert validate_bookmark("다음", "https://www.daum.net", ["daum"], DEFAULT_BOOKMARKS) is None
    assert "이미" in validate_bookmark("유튜브2", "https://x.com", ["youtube"], DEFAULT_BOOKMARKS)
    assert "http" in validate_bookmark("파일", "file:///C:/a.txt", [], DEFAULT_BOOKMARKS)
    assert validate_bookmark("카카오맵", "https://map.kakao.com", [], DEFAULT_BOOKMARKS, editing="카카오맵") is None


# ── 목록에 없는 주소: 허락 필수 ───────────────────────────
def test_open_url_needs_approval_and_shows_domain():
    opener = Recorder()
    tool = make_open_url_tool(opener)
    result, asked = run(tool, {"url": "https://www.korail.com/ticket"}, approve=False)
    assert opener.opened == [] and "허락하지 않아서" in result.content
    assert "www.korail.com" in asked[0]

    run(tool, {"url": "https://www.korail.com/ticket"}, approve=True)
    assert opener.opened == ["https://www.korail.com/ticket"]


def test_open_url_rejects_dangerous_even_if_approved():
    opener = Recorder()
    result, _ = run(make_open_url_tool(opener), {"url": "file:///C:/Windows/System32/cmd.exe"}, approve=True)
    assert result.is_error and opener.opened == []


# ── 브라우저 선택 ─────────────────────────────────────────
def test_browser_path_for():
    apps = {"Chrome": {"path": "C:/Program Files/Google/Chrome/Application/chrome.exe"},
            "Claude": {"path": "shell:AppsFolder\\Claude!App"}}
    assert browser_path_for("Chrome", apps).endswith("chrome.exe")
    assert browser_path_for("Claude", apps) == ""        # Store 앱은 주소를 넘길 수 없어 기본 브라우저로
    assert browser_path_for("", apps) == ""


# ── 문서 작성 ─────────────────────────────────────────────
@pytest.mark.parametrize("title, expected", [
    ("4박5일 제주 여행 플랜", "4박5일 제주 여행 플랜"),
    ('여행:계획/초안*?"<>|', "여행 계획 초안"),
    ("../../Windows/System32", "Windows System32"),   # 경로 이동 불가
    ("", "방부 문서"),
    ("가" * 100, "가" * 40),
])
def test_safe_filename(title, expected):
    assert safe_filename(title) == expected


def test_unique_path_never_overwrites(tmp_path):
    (tmp_path / "메모.txt").write_text("기존")
    (tmp_path / "메모 (2).txt").write_text("기존2")
    assert unique_path(tmp_path, "메모").name == "메모 (3).txt"


def test_write_document_saves_and_opens(tmp_path):
    prompts, opener = [], Recorder()

    def writer(prompt):
        prompts.append(prompt)
        return "4박 5일 제주 여행 플랜\n\n1일차\n- 공항 도착"

    result = write_document({"title": "제주 여행 플랜", "request": "4박 5일, 렌터카, 맛집 위주"},
                            tmp_path, writer, opener, today=date(2026, 11, 30))
    path = tmp_path / "2026-11-30 제주 여행 플랜.txt"
    assert path.read_text(encoding="utf-8").startswith("4박 5일 제주 여행 플랜")
    assert opener.opened == [path]
    assert "렌터카" in prompts[0] and "저장하고 열었어요" in result

    write_document({"title": "제주 여행 플랜", "request": "다시"}, tmp_path, writer, opener, today=date(2026, 11, 30))
    assert (tmp_path / "2026-11-30 제주 여행 플랜 (2).txt").exists()   # 덮어쓰지 않음


def test_write_document_errors(tmp_path):
    with pytest.raises(ToolError):
        write_document({"title": "x", "request": ""}, tmp_path, lambda p: "내용", Recorder())
    with pytest.raises(ToolError):
        write_document({"title": "x", "request": "써줘"}, tmp_path, lambda p: "   ", Recorder())


def test_write_document_saved_even_if_open_fails(tmp_path):
    def broken(path):
        raise OSError("메모장 없음")
    result = write_document({"title": "메모", "request": "써줘"}, tmp_path, lambda p: "내용", broken)
    assert "열지는 못했어요" in result and list(tmp_path.glob("*.txt"))


def test_document_tool_is_notify():
    tool = make_document_tool(Recorder(), lambda p: "x")
    assert tool.permission == "notify" and "메모장" in tool.description


def test_open_folder_tool(tmp_path):
    opener = Recorder()
    result, _ = run(make_open_folder_tool(tmp_path / "문서", opener), {})
    assert opener.opened == [tmp_path / "문서"] and (tmp_path / "문서").is_dir()


# ── 설정·도구 등록 ────────────────────────────────────────
def test_settings_bookmarks_default_and_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings.load(path)
    assert "카카오맵" in s.bookmarks
    s.bookmarks["다음"] = {"url": "https://www.daum.net", "aliases": []}
    s.browser, s.documents_dir = "Chrome", str(tmp_path / "docs")
    s.save()
    loaded = Settings.load(path)
    assert "다음" in loaded.bookmarks and loaded.browser == "Chrome"
    assert loaded.documents_folder() == tmp_path / "docs"
    assert DEFAULT_BOOKMARKS.get("다음") is None          # 기본값 자체는 바뀌지 않음


def test_build_tools_includes_web_and_document_tools(tmp_path):
    s = Settings.load(tmp_path / "settings.json")
    names = set(build_tools(s, writer=lambda p: "x").names())
    assert {"search_web", "open_site", "open_url", "write_document", "open_documents_folder"} <= names
    assert "write_document" not in build_tools(s).names()   # writer가 없으면 문서 작성은 빠짐


def test_refresh_web_tools_follows_bookmarks(tmp_path):
    s = Settings.load(tmp_path / "settings.json")
    reg = build_tools(s, writer=lambda p: "x")
    s.bookmarks = {}
    refresh_web_tools(reg, s, writer=lambda p: "x")
    assert reg.get("open_site") is None and reg.get("search_web") is not None
