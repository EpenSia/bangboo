"""놀아주기·간식: 말로만이 아니라 직접 해 보는 상호작용과 보상.

- 간식: 기본 간식(쿠키·우유·배터리)은 언제든, 하루에 효과는 FREE_SNACKS_PER_DAY번까지 (그 뒤로는 '배불러요').
  특별 간식(별사탕·고급 배터리·케이크)은 '간식 포인트'로 산다.
- 포인트: 집중 모드를 끝내면(5분마다 1점), 미니게임에서 이기면 쌓인다. 게임으로 버는 포인트는 하루 한도가 있다.
- 미니게임: 가위바위보, 반응속도, 숫자 맞히기(업다운). 놀아 주면 기분·친밀도가 오르고 에너지는 조금 준다.
  에너지가 너무 낮으면 방부가 '간식 먼저…' 하고 놀지 않는다.
- 모두 PC 안에서 처리 (API 비용 없음). 기록은 data/play.json.
"""

from __future__ import annotations

import json
import random
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

FREE_SNACKS_PER_DAY = 3
GAME_POINTS_PER_DAY = 15
PLAY_EFFECT_PER_DAY = 10          # 하루에 기분이 오르는 놀이 횟수 (그 뒤로는 재미는 있지만 수치 변화 없음)
MIN_ENERGY_TO_PLAY = 15
PLAY_EFFECT = (5, -3, 1)          # 한 판 놀 때 (기분, 에너지, 친밀도)


@dataclass(frozen=True)
class Snack:
    id: str
    name: str
    emoji: str
    effect: tuple[int, int, int]   # (기분, 에너지, 친밀도)
    price: int = 0                 # 0 = 기본 간식
    line: str = ""                 # 먹을 때 방부의 말
    fx: str = "crumbs"             # 화면 효과: crumbs / hearts / sparkles / bolt


SNACKS = [
    Snack("cookie", "쿠키", "🍪", (12, 8, 1), line="바삭바삭! 쿠키 최고예요!", fx="crumbs"),
    Snack("milk", "우유", "🥛", (8, 10, 1), line="꿀꺽꿀꺽… 고소해요!", fx="hearts"),
    Snack("battery", "배터리", "🔋", (5, 30, 0), line="찌릿! 충전 완료예요!", fx="bolt"),
    Snack("candy", "별사탕", "⭐", (20, 10, 3), price=10, line="반짝반짝 별사탕이다! 아껴 먹을게요!", fx="sparkles"),
    Snack("power", "고급 배터리", "⚡", (10, 100, 2), price=15, line="우와, 고급 배터리! 힘이 넘쳐요!", fx="bolt"),
    Snack("cake", "케이크", "🍰", (35, 20, 6), price=25, line="케이크…! 주인님 정말 최고예요!", fx="hearts"),
]
SNACK_BY_ID = {s.id: s for s in SNACKS}


@dataclass
class Outcome:
    """간식·게임 한 번의 결과 → 화면이 말풍선·효과·상태 반영에 씀."""
    ok: bool
    text: str
    emotion: str = "happy"
    effect: tuple[int, int, int] = (0, 0, 0)   # 상태에 더할 값 (0이면 반영 안 함)
    fx: str = ""
    points: int = 0                             # 이번에 얻은(+)·쓴(-) 포인트
    announce: bool = True                       # 방부 말풍선으로 말할지 (게임 중 힌트는 게임 창에만)


@dataclass
class PlayRecord:
    points: int = 0
    day: str = ""                  # 아래 '오늘' 숫자들의 날짜
    free_snacks: int = 0
    game_points: int = 0
    plays: int = 0
    reaction_best_ms: int = 0
    updown_best: int = 0
    rps: dict = field(default_factory=lambda: {"win": 0, "lose": 0, "draw": 0})
    snacks_eaten: dict = field(default_factory=dict)


class PlayBook:
    """포인트·기록 보관 + 간식·게임 결과 계산. 화면 스레드에서만 쓰지만 안전하게 잠금."""

    def __init__(self, path: str | Path = "data/play.json", now: Callable[[], datetime] = datetime.now):
        self.path = Path(path)
        self.now = now
        self._lock = threading.RLock()
        self.rec = PlayRecord()
        self._load()

    # ── 하루 단위 초기화 ──────────────────────────────────
    def _today(self) -> None:
        today = self.now().date().isoformat()
        if self.rec.day != today:
            self.rec.day, self.rec.free_snacks, self.rec.game_points, self.rec.plays = today, 0, 0, 0

    @property
    def points(self) -> int:
        return self.rec.points

    def free_left(self) -> int:
        with self._lock:
            self._today()
            return max(0, FREE_SNACKS_PER_DAY - self.rec.free_snacks)

    def game_points_left(self) -> int:
        with self._lock:
            self._today()
            return max(0, GAME_POINTS_PER_DAY - self.rec.game_points)

    # ── 포인트 ────────────────────────────────────────────
    def earn(self, amount: int, from_game: bool = False) -> int:
        """실제로 받은 포인트 (게임은 하루 한도까지만)."""
        with self._lock:
            self._today()
            if amount <= 0:
                return 0
            if from_game:
                amount = min(amount, GAME_POINTS_PER_DAY - self.rec.game_points)
                if amount <= 0:
                    return 0
                self.rec.game_points += amount
            self.rec.points += amount
            self._save()
            return amount

    def focus_reward(self, minutes: int) -> int:
        """집중을 끝냈을 때: 5분마다 1점 (최소 1점, 최대 12점)."""
        if minutes <= 0:
            return 0
        return self.earn(max(1, min(12, minutes // 5)))

    # ── 간식 ──────────────────────────────────────────────
    def feed(self, snack_id: str) -> Outcome:
        snack = SNACK_BY_ID.get(snack_id)
        if snack is None:
            return Outcome(False, "그런 간식은 없어요.", "confused")
        with self._lock:
            self._today()
            if snack.price:
                if self.rec.points < snack.price:
                    need = snack.price - self.rec.points
                    return Outcome(False, f"{snack.name}은(는) {snack.price}포인트예요. {need}포인트가 더 필요해요! "
                                          "집중 모드를 끝내거나 게임에서 이기면 모을 수 있어요.", "sad")
                self.rec.points -= snack.price
                spent = -snack.price
            else:
                if self.rec.free_snacks >= FREE_SNACKS_PER_DAY:
                    self._count(snack)
                    self._save()
                    return Outcome(True, f"{snack.emoji} 냠… 고마워요! 그런데 오늘은 벌써 배불러요. 내일 또 주세요!",
                                   "happy", fx="crumbs")
                self.rec.free_snacks += 1
                spent = 0
            self._count(snack)
            self._save()
        left = self.free_left()
        tail = f" (오늘 기본 간식 {left}번 더)" if not snack.price else f" (남은 포인트 {self.rec.points})"
        return Outcome(True, f"{snack.emoji} {snack.line}{tail}", "excited", snack.effect, snack.fx, spent)

    def _count(self, snack: Snack) -> None:
        self.rec.snacks_eaten[snack.id] = int(self.rec.snacks_eaten.get(snack.id, 0)) + 1

    # ── 놀이 공통 ─────────────────────────────────────────
    def can_play(self, energy: float) -> Outcome | None:
        """놀 수 없으면 그 이유 (None = 놀 수 있음)."""
        if energy < MIN_ENERGY_TO_PLAY:
            return Outcome(False, "힘이 없어서 못 놀겠어요… 간식이나 배터리를 먼저 주세요.", "sleepy")
        return None

    def played(self, text: str, emotion: str, won_points: int = 0, fx: str = "") -> Outcome:
        """한 판이 끝났을 때 공통 처리: 놀이 효과(하루 한도), 게임 포인트."""
        with self._lock:
            self._today()
            self.rec.plays += 1
            effect = PLAY_EFFECT if self.rec.plays <= PLAY_EFFECT_PER_DAY else (0, -1, 0)
            got = self.earn(won_points, from_game=True) if won_points else 0
            self._save()
        if won_points and got:
            text += f" (+{got}포인트)"
        elif won_points and not got:
            text += " (오늘 게임 포인트는 다 모았어요)"
        return Outcome(True, text, emotion, effect, fx, got)

    # ── 가위바위보 ────────────────────────────────────────
    RPS = ("가위", "바위", "보")
    _BEATS = {"가위": "보", "바위": "가위", "보": "바위"}

    def rps(self, mine: str, rng: random.Random | None = None) -> Outcome:
        if mine not in self.RPS:
            return Outcome(False, "가위, 바위, 보 중에서 골라 주세요.", "confused", announce=False)
        theirs = (rng or random).choice(self.RPS)
        if mine == theirs:
            result, text, emo = "draw", f"방부도 {theirs}! 비겼어요. 한 판 더?", "confused"
        elif self._BEATS[mine] == theirs:
            result, text, emo = "win", f"방부는 {theirs}… 졌다! 주인님 강해요!", "sad"
        else:
            result, text, emo = "lose", f"방부는 {theirs}! 이겼다~ 웅나나!", "excited"
        with self._lock:
            self.rec.rps[result] = int(self.rec.rps.get(result, 0)) + 1
        return self.played(text, emo, won_points=1 if result == "win" else 0,
                           fx="sparkles" if result == "lose" else "")

    # ── 반응속도 ──────────────────────────────────────────
    def reaction(self, ms: int | None) -> Outcome:
        """ms = 신호부터 클릭까지 (None = 신호 전에 누름)."""
        if ms is None:
            return self.played("앗, 신호 전에 눌렀어요! 다시 해요.", "confused")
        with self._lock:
            best = self.rec.reaction_best_ms
            new_best = best == 0 or ms < best
            if new_best:
                self.rec.reaction_best_ms = ms
        if ms < 200:
            word = "번개 같아요!"
        elif ms < 300:
            word = "엄청 빨라요!"
        elif ms < 450:
            word = "좋아요!"
        else:
            word = "조금 느긋했어요~"
        text = f"{ms}ms! {word}" + (" 최고 기록이에요!" if new_best and best else "")
        return self.played(text, "excited" if new_best else "happy",
                           won_points=2 if new_best and best else 0, fx="sparkles" if new_best and best else "")

    # ── 기록 ──────────────────────────────────────────────
    def summary(self) -> str:
        r = self.rec
        best = f"{r.reaction_best_ms}ms" if r.reaction_best_ms else "없음"
        ud = f"{r.updown_best}번" if r.updown_best else "없음"
        return (f"간식 포인트 {r.points} · 가위바위보 {r.rps.get('win', 0)}승 {r.rps.get('lose', 0)}패 "
                f"{r.rps.get('draw', 0)}무 · 반응속도 최고 {best} · 업다운 최고 {ud}")

    # ── 저장 ──────────────────────────────────────────────
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        rec = PlayRecord()
        for key in PlayRecord.__dataclass_fields__:
            if key in data:
                setattr(rec, key, data[key])
        try:
            rec.points = max(0, int(rec.points))
            rec.free_snacks, rec.game_points, rec.plays = int(rec.free_snacks), int(rec.game_points), int(rec.plays)
            rec.reaction_best_ms, rec.updown_best = int(rec.reaction_best_ms), int(rec.updown_best)
            rec.rps = dict(rec.rps) if isinstance(rec.rps, dict) else {"win": 0, "lose": 0, "draw": 0}
            rec.snacks_eaten = dict(rec.snacks_eaten) if isinstance(rec.snacks_eaten, dict) else {}
            rec.day = str(rec.day)
        except (TypeError, ValueError):
            return
        self.rec = rec

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.rec.__dict__, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass


class UpDown:
    """숫자 맞히기: 방부가 1~100 중 하나를 생각하고, 7번 안에 맞히면 승리."""
    LOW, HIGH, TRIES = 1, 100, 7

    def __init__(self, book: PlayBook, rng: random.Random | None = None):
        self.book = book
        self.answer = (rng or random).randint(self.LOW, self.HIGH)
        self.tries = 0
        self.done = False

    def guess(self, n: int) -> Outcome:
        if self.done:
            return Outcome(False, "이번 판은 끝났어요. 새로 시작해 주세요.", "neutral", announce=False)
        if not self.LOW <= n <= self.HIGH:
            return Outcome(False, f"{self.LOW}부터 {self.HIGH} 사이로 말해 주세요!", "confused", announce=False)
        self.tries += 1
        left = self.TRIES - self.tries
        if n == self.answer:
            self.done = True
            with self.book._lock:
                best = self.book.rec.updown_best
                new_best = best == 0 or self.tries < best
                if new_best:
                    self.book.rec.updown_best = self.tries
            points = 3 + (2 if self.tries <= 4 else 0)
            text = f"정답! {self.answer}였어요. {self.tries}번 만에 맞혔어요!" + (" 최고 기록!" if new_best and best else "")
            return self.book.played(text, "sad" if self.tries <= 3 else "confused", won_points=points, fx="sparkles")
        if left <= 0:
            self.done = True
            return self.book.played(f"땡! 정답은 {self.answer}였어요. 방부 승리~", "excited")
        hint = "업! 더 커요 ⬆" if n < self.answer else "다운! 더 작아요 ⬇"
        return Outcome(True, f"{hint} (남은 기회 {left}번)", "happy", announce=False)
