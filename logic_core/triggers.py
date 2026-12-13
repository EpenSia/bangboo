"""능동 트리거: 방부가 먼저 말을 거는 구조.

트리거(Trigger)는 "지금 알려 줄 것이 있는지"만 판단해서 알림(Notice)을 만든다.
알림 관리자(NoticeManager)는 언제 실제로 말할지 정한다. Office 길잡이의 교훈 = '필요 없을 때 끼어들지 않기':
- 같은 알림은 한 번만 (id로 중복 방지, 파일에 기록해서 껐다 켜도 유지)
- 조용한 시간(기본 23시~8시)에는 미뤘다가 나중에
- 방해 금지 모드에서는 '긴급'만
- 하루 알림 횟수 제한 (긴급은 예외)
- 전체 화면(게임 등) 중이면 미룸 → 화면 쪽에서 busy로 알려 줌

알림 문장은 미리 정해 둔 글이라 API 비용이 들지 않는다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from typing import Callable, Protocol

from logic_core.logs import get_logger
from logic_core.keystore import KeyInfo

PRIORITY_ORDER = {"urgent": 0, "warn": 1, "info": 2}


@dataclass(frozen=True)
class Notice:
    id: str                   # 같은 id는 한 번만 알림
    text: str                 # 방부가 할 말 (자막)
    emotion: str = "neutral"
    priority: str = "info"    # info / warn / urgent
    action: str | None = None  # 예: "open_settings:API 키" — 화면에서 버튼·메뉴로 처리
    counts: bool = True       # False면 하루 알림 횟수에 넣지 않음 (생일처럼 1년에 한 번뿐인 것)
    reason: str = ""          # 왜 이 말을 했는지 (다음 대화에서 Claude가 이어서 설명할 수 있게)


class Trigger(Protocol):
    def check(self, now: datetime) -> list[Notice]: ...


# ── API 키 만료 트리거 ────────────────────────────────────
# (남은 날 이하, 단계 이름, 우선순위, 감정, 문장)
KEY_EXPIRY_STEPS = [
    (-10_000, "expired", "urgent", "sad", "API 키가 만료됐어요! 새 키를 등록해야 제가 대답할 수 있어요."),
    (0, "d0", "urgent", "confused", "API 키가 오늘 만료돼요! 오늘 안에 새 키를 등록해 주세요."),
    (1, "d1", "warn", "confused", "API 키가 내일 만료돼요. 미리 새 키를 등록해 두면 좋아요."),
    (3, "d3", "warn", "neutral", "API 키 만료가 {days}일 남았어요. Console에서 새 키를 준비해 주세요."),
    (7, "d7", "info", "neutral", "API 키 만료가 {days}일 남았어요. 시간 날 때 새 키를 준비해 두세요."),
]


class KeyExpiryTrigger:
    """키 만료일이 D-7, D-3, D-1, 당일, 만료 후가 될 때 한 번씩 알린다."""

    def __init__(self, get_info: Callable[[], KeyInfo]):
        self.get_info = get_info

    def check(self, now: datetime) -> list[Notice]:
        info = self.get_info()
        days = info.days_left(now.date())
        if days is None:
            return []
        if days < 0:
            step = KEY_EXPIRY_STEPS[0]
        else:
            # 남은 날을 넘지 않는 가장 가까운 단계 (예: 5일 남음 → D-7 단계, 2일 남음 → D-3 단계)
            candidates = [s for s in KEY_EXPIRY_STEPS[1:] if days <= s[0]]
            if not candidates:
                return []
            step = min(candidates, key=lambda s: s[0])
        _, name, priority, emotion, text = step
        return [Notice(
            id=f"key-expiry:{info.expires_at}:{info.hint}:{name}",   # 새 키를 등록하면 id가 바뀌어 다시 알림
            text=text.format(days=days),
            emotion=emotion,
            priority=priority,
            action="open_settings:API 키",
        )]


# ── 알림 관리자 ───────────────────────────────────────────
@dataclass
class NoticePolicy:
    quiet_start: time = time(23, 0)
    quiet_end: time = time(8, 0)
    daily_limit: int = 5          # 하루 최대 알림 수 (긴급 제외)

    def is_quiet(self, t: time) -> bool:
        if self.quiet_start == self.quiet_end:
            return False
        if self.quiet_start < self.quiet_end:                 # 예: 13시~14시
            return self.quiet_start <= t < self.quiet_end
        return t >= self.quiet_start or t < self.quiet_end   # 예: 23시~8시 (자정을 넘김)


@dataclass
class NoticeState:
    fired: list[str] = field(default_factory=list)      # 이미 알린 id
    day: str = ""                                        # count가 몇 월 며칠 기준인지
    count: int = 0                                       # 그날 알린 수 (긴급 제외)
    do_not_disturb: bool = False


class NoticeManager:
    MAX_FIRED = 500   # 기록이 끝없이 커지지 않게

    def __init__(self, triggers: list[Trigger], path: str | Path = "data/notices.json",
                 policy: NoticePolicy | None = None):
        self.triggers = list(triggers)
        self.path = Path(path)
        self.policy = policy or NoticePolicy()
        self.state = self._load()

    # 방해 금지
    @property
    def do_not_disturb(self) -> bool:
        return self.state.do_not_disturb

    def set_do_not_disturb(self, on: bool) -> None:
        self.state.do_not_disturb = on
        self._save()

    def poll(self, now: datetime | None = None, busy: bool = False) -> list[Notice]:
        """지금 말해야 할 알림을 돌려주고, 돌려준 것은 '알림 완료'로 기록한다.

        busy: 대답을 만드는 중이거나 전체 화면(게임 등)일 때 True → 이번엔 미룸"""
        now = now or datetime.now()
        if busy or self.policy.is_quiet(now.time()):
            return []
        today = now.date().isoformat()
        if self.state.day != today:
            self.state.day, self.state.count = today, 0

        pending: list[Notice] = []
        for trigger in self.triggers:
            try:
                pending += trigger.check(now)
            except Exception:
                get_logger("triggers").exception("트리거 확인 실패: %s", type(trigger).__name__)
                continue   # 트리거 하나가 고장 나도 다른 알림은 계속
        fired = set(self.state.fired)
        pending = sorted((n for n in pending if n.id not in fired), key=lambda n: PRIORITY_ORDER.get(n.priority, 9))

        deliver = []
        for notice in pending:
            urgent = notice.priority == "urgent"
            if self.state.do_not_disturb and not urgent:
                continue
            limited = not urgent and notice.counts
            if limited and self.state.count >= self.policy.daily_limit:
                continue
            deliver.append(notice)
            self.state.fired.append(notice.id)
            if limited:
                self.state.count += 1
            break   # 한 번에 하나씩만 말함 (말풍선이 겹치지 않게). 나머지는 다음 확인 때

        if deliver:
            self.state.fired = self.state.fired[-self.MAX_FIRED:]
            self._save()
        return deliver

    # 저장
    def _load(self) -> NoticeState:
        if not self.path.exists():
            return NoticeState()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return NoticeState(
                fired=[str(x) for x in data.get("fired", [])],
                day=str(data.get("day", "")),
                count=int(data.get("count", 0)),
                do_not_disturb=bool(data.get("do_not_disturb", False)),
            )
        except (json.JSONDecodeError, TypeError, ValueError):
            return NoticeState()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"fired": self.state.fired, "day": self.state.day, "count": self.state.count,
                "do_not_disturb": self.state.do_not_disturb}
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
