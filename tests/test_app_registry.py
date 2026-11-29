"""앱 등록(설정 창 '앱' 탭) 로직 테스트."""

import json

import pytest

from desktop.ui_logic import TAB_APPS, settings_target
from logic_core.abilities.apps import (
    STORE_APP_PREFIX, list_start_menu_apps, make_launch_tool, parse_aliases, validate_app_entry,
)
from logic_core.tools import ToolError, ToolRegistry

APPS = {
    "메모장": {"path": "notepad.exe", "aliases": ["notepad"]},
    "젠존제": {"path": "steam://rungameid/1", "aliases": ["ZZZ", "젠레스 존 제로"]},
}


def test_parse_aliases():
    assert parse_aliases(" 젠레스 존 제로, ZZZ ,  , zzz") == ["젠레스 존 제로", "ZZZ"]
    assert parse_aliases("") == []


@pytest.mark.parametrize("name, path, aliases, problem", [
    ("", "notepad.exe", [], "이름"),
    ("가" * 21, "notepad.exe", [], "20글자"),
    ("계산기", "", [], "경로"),
    ("노트", "notepad.exe", ["NotePad"], "이미 '메모장'"),         # 별칭이 다른 앱 별칭과 겹침
    ("zzz", "calc.exe", [], "이미 '젠존제'"),                       # 이름이 다른 앱 별칭과 겹침
    ("메 모 장", "calc.exe", [], "이미 '메모장'"),                  # 띄어쓰기·대소문자 무시
    ("나쁜앱", "C:/tools/run.bat", [], "보안"),
    ("나쁜앱", "C:/tools/run.PS1", [], "보안"),
    ("문서", "C:/docs/a.txt", [], ".exe"),
])
def test_validate_rejects(name, path, aliases, problem):
    assert problem in validate_app_entry(name, path, aliases, APPS)


def test_validate_missing_absolute_path(tmp_path):
    assert "파일이 없어요" in validate_app_entry("게임", str(tmp_path / "game.exe"), [], APPS)


@pytest.mark.parametrize("path", [
    "calc.exe",
    STORE_APP_PREFIX + "Claude_pzs8sxrjxfjjc!Claude",
    "steam://rungameid/123",
])
def test_validate_accepts(path):
    assert validate_app_entry("계산기", path, ["calc"], APPS) is None


def test_validate_existing_exe(tmp_path):
    exe = tmp_path / "game.exe"
    exe.write_bytes(b"MZ")
    assert validate_app_entry("게임", str(exe), [], APPS) is None


def test_editing_same_app_is_not_duplicate():
    assert validate_app_entry("메모장", "notepad.exe", ["notepad"], APPS, editing="메모장") is None


def test_start_menu_list_parses_and_sorts():
    output = json.dumps([
        {"Name": "메모장", "AppID": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"},
        {"Name": "Claude", "AppID": "Claude_pzs8sxrjxfjjc!Claude"},
        {"Name": "", "AppID": "skip"},
    ], ensure_ascii=False)
    apps = list_start_menu_apps(runner=lambda cmd: output)
    assert apps[0] == ("Claude", STORE_APP_PREFIX + "Claude_pzs8sxrjxfjjc!Claude")
    assert len(apps) == 2


def test_start_menu_single_app_and_empty():
    single = json.dumps({"Name": "Claude", "AppID": "X!Y"})
    assert list_start_menu_apps(runner=lambda cmd: single) == [("Claude", STORE_APP_PREFIX + "X!Y")]
    assert list_start_menu_apps(runner=lambda cmd: "") == []


def test_start_menu_failure_is_tool_error():
    def fail(cmd):
        raise OSError("powershell 없음")
    with pytest.raises(ToolError):
        list_start_menu_apps(runner=fail)


def test_start_menu_uses_powershell_get_startapps():
    seen = []
    list_start_menu_apps(runner=lambda cmd: seen.append(cmd) or "[]")
    assert seen[0][0] == "powershell" and "Get-StartApps" in seen[0][-1]


# ── 앱 목록이 바뀌면 실행 도구도 바뀜 ─────────────────────
def test_registry_replace_updates_launch_tool():
    reg = ToolRegistry()
    reg.register(make_launch_tool(APPS))
    assert reg.get("launch_app").input_schema["properties"]["app"]["enum"] == ["메모장", "젠존제"]

    new_apps = {**APPS, "계산기": {"path": "calc.exe", "aliases": []}}
    reg.replace("launch_app", make_launch_tool(new_apps))
    assert "계산기" in reg.get("launch_app").input_schema["properties"]["app"]["enum"]

    reg.replace("launch_app", make_launch_tool({}))   # 앱을 다 지우면 도구도 빠짐
    assert reg.get("launch_app") is None
    reg.unregister("없는도구")                           # 없는 걸 빼도 오류 없음


# ── 말로 앱 탭 열기 ───────────────────────────────────────
@pytest.mark.parametrize("text", ["앱 등록해줘", "프로그램 추가하고 싶어", "앱 목록 보여줘", "어플 관리 좀 열어줘", "/apps"])
def test_apps_tab_phrases(text):
    assert settings_target(text) == TAB_APPS


@pytest.mark.parametrize("text", ["메모장 앱 켜줘", "젠존제 켜줘", "클로드 앱 실행해줘", "앱 등록된 거 뭐 있어?"])
def test_launch_phrases_do_not_open_settings(text):
    assert settings_target(text) is None
