"""방부 기억 장치.

세 종류의 기억을 다룬다.
- ShortTermMemory : 지금 대화의 최근 몇 턴 (LLM messages로 그대로 넘김)
- FactMemory      : 주인 이름, 좋아하는 것 같은 '사실' (키-값)
- EpisodicMemory  : "지난주에 시험 때문에 힘들어했다" 같은 '사건' (검색해서 꺼냄)

에피소드 검색은 외부 패키지 없이 '글자 2-gram 유사도'로 한다.
한국어는 조사가 붙어도("시험이", "시험을") 2-gram이 겹쳐서 꽤 잘 맞는다.
나중에 임베딩 모델로 바꾸고 싶으면 similarity() 하나만 갈아끼우면 된다.
"""

from __future__ import annotations

import json
import math
import re
import threading
import uuid
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

# ── 검색 점수 가중치 ──────────────────────────────────────
W_SIMILARITY = 0.7     # 질문과 얼마나 관련 있는지
W_RECENCY = 0.15       # 얼마나 최근 일인지
W_IMPORTANCE = 0.15    # 얼마나 중요한 일인지
RECENCY_HALF_LIFE_DAYS = 14   # 2주마다 '최근성' 점수가 절반이 됨
MIN_SIMILARITY = 0.08         # 이보다 관련 없으면 아예 안 꺼냄
DUPLICATE_SIMILARITY = 0.35   # 이보다 비슷하면 같은 일로 보고 새로 저장하지 않고 갱신

# 거의 모든 기억에 들어가서 유사도만 부풀리는 말 (비교할 때 뺌)
STOPWORDS = {
    "주인", "주인이", "주인은", "주인님", "주인님이", "주인의", "주인을", "주인에게",
    "했다", "한다", "했다고", "있다", "방부", "방부가", "방부를", "방부에게",
}


# ── 텍스트 유사도 ─────────────────────────────────────────
def _bigrams(text: str) -> Counter[str]:
    words = [w for w in re.findall(r"[0-9A-Za-z가-힣]+", text.lower()) if w not in STOPWORDS]
    grams: Counter[str] = Counter()
    for w in words:
        if len(w) == 1:
            grams[w] += 1
        else:
            grams.update(w[i:i + 2] for i in range(len(w) - 1))
    return grams


def similarity(a: str, b: str) -> float:
    """두 문장의 글자 2-gram 코사인 유사도 (0~1)."""
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return 0.0
    dot = sum(ga[g] * gb[g] for g in ga.keys() & gb.keys())
    norm = math.sqrt(sum(v * v for v in ga.values())) * math.sqrt(sum(v * v for v in gb.values()))
    return dot / norm


# ── 단기 기억 ─────────────────────────────────────────────
class ShortTermMemory:
    def __init__(self, max_turns: int = 10):
        # 한 턴 = 주인 말 + 방부 답 → 메시지 2개
        self._messages: deque[dict[str, str]] = deque(maxlen=max_turns * 2)

    def add(self, role: str, content: str) -> None:
        if role not in ("user", "assistant"):
            raise ValueError("role은 'user' 또는 'assistant'여야 함")
        self._messages.append({"role": role, "content": content})

    def to_messages(self) -> list[dict[str, str]]:
        return list(self._messages)

    def clear(self) -> None:
        self._messages.clear()


# ── 사실 기억 ─────────────────────────────────────────────
class FactMemory:
    def __init__(self) -> None:
        self.facts: dict[str, dict[str, str]] = {}

    def set(self, key: str, value: str, now: datetime | None = None) -> None:
        now = now or datetime.now()
        self.facts[key] = {"value": value, "updated_at": now.isoformat()}

    def get(self, key: str) -> str | None:
        item = self.facts.get(key)
        return item["value"] if item else None

    def remove(self, key: str) -> None:
        self.facts.pop(key, None)

    def rename(self, old: str, new: str, value: str, now: datetime | None = None) -> None:
        """항목 이름·값 고치기 (순서는 그대로 유지)."""
        now = now or datetime.now()
        item = {"value": value, "updated_at": now.isoformat()}
        self.facts = {(new if k == old else k): (item if k == old else v) for k, v in self.facts.items()}
        if old not in self.facts and new not in self.facts:
            self.facts[new] = item

    def to_prompt(self) -> str:
        if not self.facts:
            return "[주인에 대해 아는 것] 아직 없음"
        lines = [f"- {k}: {v['value']}" for k, v in self.facts.items()]
        return "[주인에 대해 아는 것]\n" + "\n".join(lines)


# ── 에피소드 기억 ─────────────────────────────────────────
@dataclass
class Episode:
    text: str
    importance: int = 3                      # 1(사소함) ~ 5(아주 중요)
    created_at: datetime = field(default_factory=datetime.now)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def __post_init__(self) -> None:
        self.importance = max(1, min(5, int(self.importance)))


class EpisodicMemory:
    def __init__(self) -> None:
        self.episodes: list[Episode] = []

    def add(self, text: str, importance: int = 3, now: datetime | None = None) -> Episode:
        """에피소드를 저장한다. 거의 같은 기억이 이미 있으면 새로 만들지 않고 그 기억을 갱신한다."""
        now = now or datetime.now()
        new = Episode(text=text, importance=importance, created_at=now)

        best, best_sim = None, 0.0
        for ep in self.episodes:
            sim = similarity(text, ep.text)
            if sim > best_sim:
                best, best_sim = ep, sim
        if best is not None and best_sim >= DUPLICATE_SIMILARITY:
            best.text = text                                   # 최신 표현으로
            best.created_at = now                              # 최근 일로
            best.importance = max(best.importance, new.importance)
            return best

        self.episodes.append(new)
        return new

    def remove(self, episode_id: str) -> None:
        self.episodes = [e for e in self.episodes if e.id != episode_id]

    def get(self, episode_id: str) -> Episode | None:
        return next((e for e in self.episodes if e.id == episode_id), None)

    def update(self, episode_id: str, text: str, importance: int) -> Episode | None:
        """주인이 직접 고친 것: 날짜는 그대로 두고 내용·중요도만 (비슷한 기억과 합치지 않음)."""
        ep = self.get(episode_id)
        if ep is not None:
            ep.text = text
            ep.importance = max(1, min(5, int(importance)))
        return ep

    def search(self, query: str, k: int = 3, now: datetime | None = None) -> list[tuple[Episode, float]]:
        """질문과 관련 있는 에피소드를 점수 순으로 최대 k개 돌려준다."""
        now = now or datetime.now()
        scored = []
        for ep in self.episodes:
            sim = similarity(query, ep.text)
            if sim < MIN_SIMILARITY:
                continue
            age_days = max(0.0, (now - ep.created_at).total_seconds() / 86400)
            recency = 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)
            score = W_SIMILARITY * sim + W_RECENCY * recency + W_IMPORTANCE * (ep.importance / 5)
            scored.append((ep, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:k]


# ── 전체 기억 장치 ────────────────────────────────────────
class BangbooMemory:
    """세 기억을 묶고, 폴더 하나에 저장/불러오기 한다."""

    def __init__(self, max_turns: int = 10) -> None:
        self.short = ShortTermMemory(max_turns)
        self.facts = FactMemory()
        self.episodes = EpisodicMemory()
        # 대화 스레드(기억 저장)와 화면 스레드(기억 관리 탭)가 함께 만지므로
        self.lock = threading.RLock()

    def to_prompt(self, query: str, k: int = 3, now: datetime | None = None) -> str:
        """LLM 시스템 프롬프트에 넣을 기억 요약."""
        with self.lock:
            return self._to_prompt(query, k, now)

    def _to_prompt(self, query: str, k: int, now: datetime | None) -> str:
        parts = [self.facts.to_prompt()]
        found = self.episodes.search(query, k=k, now=now)
        if found:
            lines = [f"- ({ep.created_at:%Y-%m-%d}) {ep.text}" for ep, _ in found]
            parts.append("[관련된 지난 일]\n" + "\n".join(lines))
        return "\n\n".join(parts)

    # 단기 기억은 대화가 끝나면 사라지는 게 자연스러워서 저장하지 않는다
    def save(self, folder: str | Path) -> None:
        with self.lock:
            self._save(folder)

    def _save(self, folder: str | Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "facts.json").write_text(
            json.dumps(self.facts.facts, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        episodes = []
        for ep in self.episodes.episodes:
            d = asdict(ep)
            d["created_at"] = ep.created_at.isoformat()
            episodes.append(d)
        (folder / "episodes.json").write_text(
            json.dumps(episodes, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @classmethod
    def load(cls, folder: str | Path, max_turns: int = 10) -> BangbooMemory:
        folder = Path(folder)
        mem = cls(max_turns)
        facts_path, episodes_path = folder / "facts.json", folder / "episodes.json"
        if facts_path.exists():
            mem.facts.facts = json.loads(facts_path.read_text(encoding="utf-8"))
        if episodes_path.exists():
            loaded = []
            for d in json.loads(episodes_path.read_text(encoding="utf-8")):
                d["created_at"] = datetime.fromisoformat(d["created_at"])
                loaded.append(Episode(**d))
            # 예전에 중복으로 저장된 기억이 있으면 불러오면서 합친다 (오래된 것부터 넣어서 최신 표현이 남음)
            for ep in sorted(loaded, key=lambda e: e.created_at):
                merged = mem.episodes.add(ep.text, ep.importance, ep.created_at)
                if merged.text == ep.text and merged.created_at == ep.created_at:
                    merged.id = ep.id   # 합쳐지지 않은 기억은 원래 id 유지
        return mem


if __name__ == "__main__":
    from datetime import timedelta

    now = datetime(2026, 11, 23, 9, 0)
    mem = BangbooMemory()
    mem.facts.set("이름", "민준", now)
    mem.facts.set("좋아하는 것", "액션 게임, 커피", now)

    mem.episodes.add("주인이 자격증 시험 때문에 밤새 공부하며 힘들어했다", 4, now - timedelta(days=7))
    mem.episodes.add("주인이 시험에 합격했다고 기뻐했다", 5, now - timedelta(days=1))
    mem.episodes.add("주인이 방부에게 간식을 줬다", 2, now - timedelta(days=3))
    mem.episodes.add("주인이 새 키보드를 샀다", 2, now - timedelta(days=20))

    for q in ["요즘 시험 공부는 어때?", "나 키보드 바꿨던 거 기억나?", "오늘 날씨 어때?"]:
        print(f"\n질문: {q}")
        for ep, score in mem.episodes.search(q, now=now):
            print(f"  {score:.2f}  {ep.text}")

    print("\n── LLM에 들어갈 기억 ──")
    print(mem.to_prompt("요즘 시험 공부는 어때?", now=now))
