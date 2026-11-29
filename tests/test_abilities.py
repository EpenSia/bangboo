"""날씨·앱 실행 능력 테스트 (네트워크와 실제 앱 실행 없이 가짜로 대체)."""

import pytest

from logic_core.abilities.apps import AppLauncher, make_launch_tool
from logic_core.abilities.weather import get_weather, make_weather_tool
from logic_core.settings import Settings
from logic_core.tools import ToolError

# ── 날씨 ──────────────────────────────────────────────────
FORECAST = {
    "current": {"temperature_2m": 3.2, "apparent_temperature": 0.1, "relative_humidity_2m": 55,
                "weather_code": 61, "wind_speed_10m": 12.0},
    "daily": {"temperature_2m_max": [6.0], "temperature_2m_min": [-1.0], "precipitation_probability_max": [70]},
}


class FakeFetch:
    def __init__(self, geocode=None):
        self.geocode = geocode if geocode is not None else {"results": [
            {"name": "부산", "country": "대한민국", "latitude": 35.1, "longitude": 129.0}]}
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        return self.geocode if "geocoding" in url else FORECAST


def test_weather_default_location():
    fetch = FakeFetch()
    w = get_weather({}, Settings(), fetch)
    assert w["지역"] == "서울"
    assert w["현재"]["날씨"] == "약한 비"
    assert w["오늘"]["강수확률"] == "70%"
    assert len(fetch.urls) == 1 and "latitude=37.5665" in fetch.urls[0]


def test_weather_other_city_uses_geocoding():
    fetch = FakeFetch()
    w = get_weather({"city": "Busan"}, Settings(), fetch)
    assert w["지역"] == "부산, 대한민국"
    assert "latitude=35.1" in fetch.urls[1]


def test_weather_unknown_city():
    with pytest.raises(ToolError):
        get_weather({"city": "Nowhere"}, Settings(), FakeFetch(geocode={}))


def test_weather_bad_response():
    with pytest.raises(ToolError):
        get_weather({}, Settings(), lambda url: {"oops": 1})


def test_weather_tool_is_free():
    assert make_weather_tool(Settings(), FakeFetch()).permission == "free"


# ── 앱 실행 ───────────────────────────────────────────────
APPS = {
    "메모장": {"path": "notepad.exe", "aliases": ["notepad"]},
    "젠존제": {"path": "C:/Games/ZZZ/launcher.exe", "aliases": ["젠레스 존 제로", "ZZZ"]},
    "Claude": {"path": "", "aliases": ["클로드"]},   # 경로 없음 → 등록 안 됨
}


def test_empty_path_is_not_registered():
    assert "Claude" not in AppLauncher(APPS).apps


def test_resolve_by_alias_ignoring_case_and_spaces():
    al = AppLauncher(APPS)
    assert al.resolve("zzz") == "젠존제"
    assert al.resolve("젠레스존제로") == "젠존제"
    assert al.resolve("클로드") is None


def test_launch_runs_only_registered_path():
    launched = []
    al = AppLauncher(APPS, launcher=launched.append)
    assert "실행했어요" in al.launch({"app": "notepad"})
    assert launched == ["notepad.exe"]


def test_launch_unknown_app_lists_available():
    al = AppLauncher(APPS, launcher=lambda p: None)
    with pytest.raises(ToolError, match="등록된 앱: 메모장, 젠존제"):
        al.launch({"app": "C:/Windows/System32/cmd.exe"})


def test_launch_missing_absolute_path(tmp_path):
    al = AppLauncher({"게임": {"path": str(tmp_path / "없는파일.exe")}}, launcher=lambda p: None)
    with pytest.raises(ToolError, match="파일이 없어요"):
        al.launch({"app": "게임"})


def test_launch_tool_schema_and_permission():
    tool = make_launch_tool(APPS, launcher=lambda p: None)
    assert tool.permission == "notify"
    assert tool.input_schema["properties"]["app"]["enum"] == ["메모장", "젠존제"]
    assert tool.action_text({"app": "zzz"}) == "'젠존제'을(를) 실행할게요."


def test_no_apps_means_no_tool():
    assert make_launch_tool({"Claude": {"path": ""}}) is None


# ── 설정 ──────────────────────────────────────────────────
def test_settings_missing_file_uses_defaults(tmp_path):
    s = Settings.load(tmp_path / "none.json")
    assert s.location["name"] == "서울" and s.apps == {}


def test_settings_example_file_loads():
    s = Settings.load("config/settings.example.json")
    assert "메모장" in s.apps
