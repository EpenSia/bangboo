"""API 사용량과 예상 비용, 월 예산 알림.

API 응답마다 토큰 사용량이 같이 오므로, 그것을 달마다 모델별로 쌓아 예상 비용을 계산한다.
가격은 공식 가격표 기준이며(USD / 100만 토큰), 실제 청구액은 Claude Console에서 확인해야 한다.
일반 API 키로는 크레딧 잔액을 조회할 수 없어서, 방부가 보는 것은 '방부가 쓴 만큼'뿐이다.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from logic_core.triggers import Notice

# (입력, 출력, 캐시 읽기) USD / 100만 토큰. 캐시 쓰기는 입력의 1.25배.
# Haiku 5.5는 프롬프트 10만 토큰 이하 기준 (방부의 대화는 이 범위 안)
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}
CACHE_WRITE_MULTIPLIER = 1.25

MODEL_CHOICES = [
    ("claude-haiku-5-5", "Haiku 5.5 — 가장 빠르고 저렴 (일상 대화 추천)"),
    ("claude-sonnet-5-5", "Sonnet 5.5 — 균형 (기본)"),
    ("claude-opus-5-5", "Opus 5.5 — 가장 똑똑, 비쌈"),
]
DEFAULT_MODEL = "claude-sonnet-5-5"


WEB_SEARCH_PRICE = 10 / 1000     # Claude 웹 검색: 1,000번에 $10 (토큰 요금은 따로)


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_write: int = 0
    cache_read: int = 0
    calls: int = 0
    web_searches: int = 0          # Claude 웹 검색 횟수 (1,000번에 $10)

    def add(self, other: "Usage") -> None:
        self.input += other.input
        self.output += other.output
        self.cache_write += other.cache_write
        self.cache_read += other.cache_read
        self.calls += other.calls
        self.web_searches += other.web_searches

    def cost(self, model: str) -> float | None:
        price = PRICES.get(model)
        if price is None:
            return None
        p_in, p_out, p_read = price
        return (self.input * p_in + self.output * p_out + self.cache_write * p_in * CACHE_WRITE_MULTIPLIER
                + self.cache_read * p_read) / 1_000_000 + self.web_searches * WEB_SEARCH_PRICE


def usage_from_response(u) -> Usage:
    """anthropic 응답의 usage 객체 → Usage. 없는 값은 0."""
    def get(name):
        return int(getattr(u, name, 0) or 0)
    server = getattr(u, "server_tool_use", None)
    searches = int(getattr(server, "web_search_requests", 0) or 0) if server is not None else 0
    return Usage(get("input_tokens"), get("output_tokens"), get("cache_creation_input_tokens"),
                 get("cache_read_input_tokens"), 1, searches)


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y-%m")


class UsageTracker:
    def __init__(self, path: str | Path = "data/usage.json"):
        self.path = Path(path)
        self.lock = threading.Lock()   # 대화(작업 스레드)와 화면(설정 탭)이 함께 씀
        self.data: dict[str, dict[str, dict]] = self._load()

    def record(self, model: str, usage: Usage, now: datetime | None = None) -> None:
        with self.lock:
            month = self.data.setdefault(month_key(now), {})
            total = Usage(**month.get(model, {}))
            total.add(usage)
            month[model] = total.__dict__.copy()
            self._save()

    def month(self, key: str | None = None) -> dict[str, Usage]:
        with self.lock:
            return {m: Usage(**u) for m, u in self.data.get(key or month_key(), {}).items()}

    def month_cost(self, key: str | None = None) -> float:
        return sum((u.cost(m) or 0.0) for m, u in self.month(key).items())

    def summary(self, key: str | None = None) -> str:
        usages = self.month(key)
        if not usages:
            return "이번 달에는 아직 API를 쓰지 않았어요."
        calls = sum(u.calls for u in usages.values())
        tokens = sum(u.input + u.output + u.cache_write + u.cache_read for u in usages.values())
        searches = sum(u.web_searches for u in usages.values())
        text = f"이번 달 {calls:,}번 호출, {tokens:,} 토큰"
        if searches:
            text += f", 웹 검색 {searches:,}번"
        text += f", 예상 비용 약 ${self.month_cost(key):.2f}"
        unknown = [m for m in usages if m not in PRICES]
        if unknown:
            text += f" (가격을 모르는 모델 제외: {', '.join(unknown)})"
        return text

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (ValueError, OSError):   # 형식이 깨졌거나 UTF-8이 아님
            return {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)


# ── 예산 ──────────────────────────────────────────────────
BUDGET_STEPS = [   # (비율, 이름, 우선순위, 감정, 문장)
    (1.0, "100", "urgent", "sad", "이번 달 API 예산(${budget:.2f})을 다 썼어요! 지금까지 약 ${cost:.2f}예요."),
    (0.8, "80", "warn", "confused", "이번 달 API 예산의 80%를 썼어요. (약 ${cost:.2f} / ${budget:.2f})"),
    (0.5, "50", "info", "neutral", "이번 달 API 예산의 절반을 썼어요. (약 ${cost:.2f} / ${budget:.2f})"),
]


def over_budget(tracker: UsageTracker, budget: float) -> bool:
    return budget > 0 and tracker.month_cost() >= budget


class BudgetTrigger:
    """월 예산의 50%, 80%, 100%를 넘을 때 한 번씩 알린다. (예산 0 = 끔)"""

    def __init__(self, tracker: UsageTracker, get_budget: Callable[[], float],
                 stops_when_over: Callable[[], bool] = lambda: False):
        self.tracker = tracker
        self.get_budget = get_budget
        self.stops_when_over = stops_when_over

    def check(self, now: datetime) -> list[Notice]:
        budget = self.get_budget()
        if budget <= 0:
            return []
        cost = self.tracker.month_cost(month_key(now))
        for ratio, name, priority, emotion, text in BUDGET_STEPS:
            if cost >= budget * ratio:
                message = text.format(budget=budget, cost=cost)
                if name == "100":
                    message += (" 예산을 넘으면 대화를 쉬도록 해 두셨어요. 설정 창 '일반' 탭에서 예산을 바꿀 수 있어요."
                                if self.stops_when_over() else " 계속 쓰면 비용이 더 나가요.")
                return [Notice(id=f"budget:{month_key(now)}:{name}", text=message, emotion=emotion, priority=priority)]
        return []


def make_usage_tool(tracker: UsageTracker, get_budget: Callable[[], float]):
    """'이번 달 비용 얼마야?' 같은 질문에 답하는 도구 (무료 등급)."""
    from logic_core.tools import Tool

    def run(_args: dict) -> dict:
        budget = get_budget()
        result = {"사용량": tracker.summary(), "주의": "가격표로 계산한 예상치예요. 실제 청구액은 Claude Console에서 확인하세요."}
        if budget > 0:
            cost = tracker.month_cost()
            result["예산"] = f"${budget:.2f} 중 약 ${cost:.2f} 사용 ({cost / budget * 100:.0f}%)"
        return result

    return Tool(
        name="usage_report",
        description="이번 달 방부가 쓴 API 사용량과 예상 비용, 예산 대비 비율을 본다. 비용·사용량·예산을 물을 때 쓴다.",
        input_schema={"type": "object", "properties": {}},
        func=run, permission="free",
    )
