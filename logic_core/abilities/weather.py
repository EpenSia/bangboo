"""날씨 능력: Open-Meteo (무료, API 키 필요 없음).

권한: free (조회만 함)
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Callable

from logic_core.settings import Settings
from logic_core.tools import Tool, ToolError

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO 날씨 코드 → 한국어
WEATHER_CODES = {
    0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림",
    45: "안개", 48: "서리 안개",
    51: "약한 이슬비", 53: "이슬비", 55: "강한 이슬비",
    56: "약한 어는 이슬비", 57: "어는 이슬비",
    61: "약한 비", 63: "비", 65: "강한 비",
    66: "약한 어는 비", 67: "어는 비",
    71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈",
    80: "약한 소나기", 81: "소나기", 82: "강한 소나기",
    85: "약한 눈 소나기", 86: "강한 눈 소나기",
    95: "뇌우", 96: "우박을 동반한 뇌우", 99: "강한 우박을 동반한 뇌우",
}

Fetch = Callable[[str], dict]


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "bangboo-logic-core"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except OSError as e:   # 네트워크 끊김, 타임아웃 등
        raise ToolError(f"날씨 서버에 연결하지 못했어요 ({e})") from e


def _geocode(city: str, fetch: Fetch) -> dict:
    query = urllib.parse.urlencode({"name": city, "count": 1, "language": "ko", "format": "json"})
    results = fetch(f"{GEOCODE_URL}?{query}").get("results") or []
    if not results:
        raise ToolError(f"'{city}'라는 지역을 찾지 못했어요. 영어 도시 이름으로 다시 시도해 보세요.")
    r = results[0]
    name = r.get("name", city)
    if r.get("country"):
        name = f"{name}, {r['country']}"
    return {"name": name, "latitude": r["latitude"], "longitude": r["longitude"]}


def get_weather(args: dict, settings: Settings, fetch: Fetch = fetch_json) -> dict:
    city = (args.get("city") or "").strip()
    loc = _geocode(city, fetch) if city else settings.location

    query = urllib.parse.urlencode({
        "latitude": loc["latitude"],
        "longitude": loc["longitude"],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto",
        "forecast_days": 1,
    })
    data = fetch(f"{FORECAST_URL}?{query}")
    try:
        cur, daily = data["current"], data["daily"]
        return {
            "지역": loc["name"],
            "현재": {
                "날씨": WEATHER_CODES.get(cur["weather_code"], "알 수 없음"),
                "기온": f"{cur['temperature_2m']}°C",
                "체감": f"{cur['apparent_temperature']}°C",
                "습도": f"{cur['relative_humidity_2m']}%",
                "풍속": f"{cur['wind_speed_10m']}km/h",
            },
            "오늘": {
                "최고": f"{daily['temperature_2m_max'][0]}°C",
                "최저": f"{daily['temperature_2m_min'][0]}°C",
                "강수확률": f"{daily['precipitation_probability_max'][0]}%",
            },
        }
    except (KeyError, IndexError, TypeError) as e:
        raise ToolError("날씨 정보를 해석하지 못했어요.") from e


def make_weather_tool(settings: Settings, fetch: Fetch = fetch_json) -> Tool:
    return Tool(
        name="get_weather",
        description=(
            "현재 날씨와 오늘의 최고/최저 기온, 강수확률을 조회한다. "
            f"city를 비우면 주인의 기본 지역({settings.location['name']})을 조회한다. "
            "다른 지역은 영어 도시 이름으로 넣는다 (예: Busan, Tokyo)."
        ),
        input_schema={
            "type": "object",
            "properties": {"city": {"type": "string", "description": "도시 이름 (영어 권장). 비우면 기본 지역"}},
        },
        func=lambda args: get_weather(args, settings, fetch),
        permission="free",
    )
