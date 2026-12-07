"""방부 상태 엔진.

기분·에너지·친밀도를 LLM이 아니라 코드가 관리한다.
- 이벤트(칭찬, 꾸중, 충전 등)가 생기면 규칙대로 값이 바뀐다.
- 시간이 지나면 에너지가 줄고, 기분은 보통 상태로 돌아가며,
  오래 방치하면 삐진다.
- LLM에는 to_prompt()로 현재 상태를 문장으로 주입만 한다.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

# ── 값의 범위 ─────────────────────────────────────────────
MOOD_RANGE = (-100, 100)     # -100: 최악, 0: 보통, 100: 최고
ENERGY_RANGE = (0, 100)      # 0: 방전
AFFINITY_RANGE = (0, 100)    # 주인과의 친밀도

# ── 이벤트 규칙: 이벤트 이름 → (기분, 에너지, 친밀도) 변화량 ──
EVENT_EFFECTS: dict[str, tuple[int, int, int]] = {
    "chat":      (+3,  -2, +1),   # 평범한 대화
    "praise":    (+20, 0,  +3),   # 칭찬받음
    "scold":     (-25, 0,  -2),   # 혼남
    "charge":    (+10, +60, 0),   # 충전
    "snack":     (+15, +10, +2),  # 간식
    "task_done": (+10, -10, +1),  # 일을 끝냄
    "task_fail": (-10, -10, 0),   # 일에 실패함
}

# ── 시간에 따른 변화 ──────────────────────────────────────
ENERGY_DRAIN_PER_HOUR = 4        # 켜져 있으면 시간당 에너지 감소
MOOD_RECOVERY_PER_HOUR = 5       # 기분이 0(보통)으로 돌아가는 속도
LONELY_AFTER_HOURS = 6           # 이 시간 넘게 방치하면 삐지기 시작
LONELY_MOOD_PER_HOUR = 6         # 방치 중 시간당 기분 감소

# ── 꺼져 있던 시간(잠) ────────────────────────────────────
SLEEP_CHARGE_PER_HOUR = 20       # 자는 동안 시간당 에너지 충전
MAX_OFFLINE_LONELY = 30          # 오래 꺼져 있어도 서운함은 이 이상 쌓이지 않음


def _clamp(value: float, bounds: tuple[int, int]) -> float:
    low, high = bounds
    return max(low, min(high, value))


@dataclass
class BangbooState:
    mood: float = 20.0
    energy: float = 80.0
    affinity: float = 10.0
    last_update: datetime = field(default_factory=datetime.now)
    last_interaction: datetime = field(default_factory=datetime.now)

    # ── 시간 경과 ─────────────────────────────────────────
    def tick(self, now: datetime | None = None) -> None:
        """마지막 갱신 이후 흐른 시간만큼 상태를 바꾼다."""
        now = now or datetime.now()
        hours = (now - self.last_update).total_seconds() / 3600
        if hours <= 0:
            return

        self.energy = _clamp(self.energy - ENERGY_DRAIN_PER_HOUR * hours, ENERGY_RANGE)

        # 이번 구간을 '평소 시간'과 '방치 기준을 넘긴 시간'으로 나눈다
        lonely_start = self.last_interaction.timestamp() + LONELY_AFTER_HOURS * 3600
        lonely_hours = (now.timestamp() - max(lonely_start, self.last_update.timestamp())) / 3600
        lonely_hours = max(0.0, min(hours, lonely_hours))
        normal_hours = hours - lonely_hours

        # 평소에는 기분이 0(보통) 쪽으로 서서히 돌아온다 (0을 넘어가지는 않음)
        recovery = MOOD_RECOVERY_PER_HOUR * normal_hours
        if self.mood > 0:
            self.mood = max(0.0, self.mood - recovery)
        elif self.mood < 0:
            self.mood = min(0.0, self.mood + recovery)

        # 방치 중에는 회복 없이 점점 삐진다
        self.mood = _clamp(self.mood - LONELY_MOOD_PER_HOUR * lonely_hours, MOOD_RANGE)

        self.last_update = now

    # ── 다시 켜졌을 때 ────────────────────────────────────
    def wake(self, now: datetime | None = None) -> None:
        """프로그램이 꺼져 있던 시간을 '잠'으로 처리한다. 프로그램을 켤 때 한 번 부른다.

        - 에너지는 자는 동안 충전된다 (깨어 있을 때처럼 닳지 않음)
        - 기분은 보통 쪽으로 돌아오지만, 오래 방치됐으면 서운함이 남는다 (상한 있음)
        """
        now = now or datetime.now()
        hours = (now - self.last_update).total_seconds() / 3600
        if hours <= 0:
            return

        self.energy = _clamp(self.energy + SLEEP_CHARGE_PER_HOUR * hours, ENERGY_RANGE)

        recovery = MOOD_RECOVERY_PER_HOUR * hours
        if self.mood > 0:
            self.mood = max(0.0, self.mood - recovery)
        elif self.mood < 0:
            self.mood = min(0.0, self.mood + recovery)

        lonely_start = self.last_interaction.timestamp() + LONELY_AFTER_HOURS * 3600
        lonely_hours = max(0.0, (now.timestamp() - max(lonely_start, self.last_update.timestamp())) / 3600)
        lonely_drop = min(LONELY_MOOD_PER_HOUR * lonely_hours, MAX_OFFLINE_LONELY)
        self.mood = _clamp(self.mood - lonely_drop, MOOD_RANGE)

        self.last_update = now

    # ── 테스트용: 에너지 직접 설정 ────────────────────────
    def set_energy(self, level: float, now: datetime | None = None) -> None:
        """에너지를 정해진 값으로 맞춘다 (/energy 명령용). 기분·친밀도는 건드리지 않는다."""
        self.tick(now)   # 지금까지 흐른 시간을 먼저 반영해야 설정값이 바로 깎이지 않음
        self.energy = _clamp(level, ENERGY_RANGE)

    # ── 이벤트 ────────────────────────────────────────────
    def apply_event(self, event: str, now: datetime | None = None) -> None:
        """이벤트를 반영한다. 반영 전에 흐른 시간부터 계산한다."""
        if event not in EVENT_EFFECTS:
            raise ValueError(f"알 수 없는 이벤트: {event}")
        now = now or datetime.now()
        self.tick(now)

        self._apply(*EVENT_EFFECTS[event], now)

    def apply_effect(self, d_mood: float, d_energy: float, d_affinity: float, now: datetime | None = None) -> None:
        """간식·놀이처럼 정해진 이벤트 이름이 없는 변화 (play.py). 친밀도 보너스는 같게."""
        now = now or datetime.now()
        self.tick(now)
        self._apply(d_mood, d_energy, d_affinity, now)

    def _apply(self, d_mood: float, d_energy: float, d_affinity: float, now: datetime) -> None:
        # 친밀도가 높을수록 좋은 일에 더 기뻐하고, 꾸중에 덜 상처받는다
        bonus = 1 + self.affinity / 200   # 1.0 ~ 1.5배
        d_mood = d_mood * bonus if d_mood > 0 else d_mood / bonus

        self.mood = _clamp(self.mood + d_mood, MOOD_RANGE)
        self.energy = _clamp(self.energy + d_energy, ENERGY_RANGE)
        self.affinity = _clamp(self.affinity + d_affinity, AFFINITY_RANGE)
        self.last_interaction = now

    # ── 감정 라벨 (speech.py의 EMOTION_STYLE과 같은 이름) ──
    def emotion(self) -> str:
        if self.energy < 20:
            return "sleepy"
        # 기준값은 to_prompt()의 기분 5단계 경계(-60/-20/20/60)와 맞춘다
        if self.mood <= -60:
            return "angry"
        if self.mood <= -20:
            return "sad"
        if self.mood >= 60:
            return "excited"
        if self.mood >= 20:
            return "happy"
        return "neutral"

    # ── LLM 주입용 문장 ───────────────────────────────────
    def to_prompt(self) -> str:
        def level(value: float, labels: list[str], bounds: tuple[int, int]) -> str:
            low, high = bounds
            ratio = (value - low) / (high - low)
            return labels[min(len(labels) - 1, int(ratio * len(labels)))]

        mood = level(self.mood, ["아주 나쁨(삐짐)", "나쁨", "보통", "좋음", "아주 좋음"], MOOD_RANGE)
        energy = level(self.energy, ["거의 방전", "피곤함", "보통", "활발함"], ENERGY_RANGE)
        affinity = level(self.affinity, ["서먹함", "조금 친함", "친함", "아주 친함"], AFFINITY_RANGE)
        return (
            f"[방부 현재 상태] 기분: {mood} / 에너지: {energy} / "
            f"주인과의 친밀도: {affinity} / 기본 감정: {self.emotion()}"
        )

    # ── 저장/불러오기 ─────────────────────────────────────
    def save(self, path: str | Path) -> None:
        data = asdict(self)
        data["last_update"] = self.last_update.isoformat()
        data["last_interaction"] = self.last_interaction.isoformat()
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> BangbooState:
        path = Path(path)
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        data["last_update"] = datetime.fromisoformat(data["last_update"])
        data["last_interaction"] = datetime.fromisoformat(data["last_interaction"])
        return cls(**data)


if __name__ == "__main__":
    from datetime import timedelta

    from logic_core.speech import make_speech

    t = datetime(2026, 11, 23, 9, 0)
    state = BangbooState(last_update=t, last_interaction=t)

    def show(label: str) -> None:
        emo = state.emotion()
        print(f"{label:22} {make_speech(label, emo):22} {state.to_prompt()}")

    show("처음 켰을 때")
    state.apply_event("praise", t)
    show("칭찬받음")
    state.apply_event("snack", t)
    show("간식까지 받음")
    t += timedelta(hours=10)
    state.tick(t)
    show("10시간 방치")
    state.apply_event("scold", t)
    show("거기에 혼나기까지")
    t += timedelta(hours=8)
    state.tick(t)
    show("또 8시간 지남")
    state.apply_event("charge", t)
    show("충전해줌")
