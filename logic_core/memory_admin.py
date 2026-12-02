"""기억 관리: 방부가 기억하는 '사실'과 '일'을 주인이 보고·고치고·지운다.

- 설정 창 '기억' 탭(화면 스레드)과 대화(작업자 스레드)가 같은 기억을 만지므로 memory.lock 안에서 바꾸고 바로 저장한다.
- "그거 잊어줘"는 forget_memory 도구: 지울 후보를 찾아 허락 창에 그대로 보여 주고, 허락하면 지운다.
  지운 뒤에는 지금 대화 흐름(단기 기억)도 비워서, 방금 대화를 보고 다시 기억하는 일을 막는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from logic_core.memory import BangbooMemory, Episode, similarity
from logic_core.tools import Tool, ToolError

MAX_KEY = 30
MAX_VALUE = 300
MAX_EPISODE = 300
FORGET_SIMILARITY = 0.25
MAX_FORGET = 5
SEARCH_SIMILARITY = 0.12


@dataclass
class FactRow:
    key: str
    value: str
    updated_at: str      # 'YYYY-MM-DD HH:MM' (모르면 "")


@dataclass
class EpisodeRow:
    id: str
    text: str
    importance: int
    created_at: datetime


def _when(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return ""


def _contains(hay: str, needle: str) -> bool:
    norm = lambda t: re.sub(r"\s+", "", t.lower())   # noqa: E731
    return bool(needle.strip()) and norm(needle) in norm(hay)


class MemoryEditor:
    def __init__(self, memory: Callable[[], BangbooMemory], folder: str | Path,
                 now: Callable[[], datetime] = datetime.now):
        """memory: 지금 기억 장치를 돌려주는 함수 (키를 바꾸는 등으로 core가 바뀌어도 따라가게)."""
        self._memory = memory
        self.folder = Path(folder)
        self.now = now

    @property
    def memory(self) -> BangbooMemory:
        return self._memory()

    def _commit(self) -> None:
        self.memory.save(self.folder)

    # ── 보기 ──────────────────────────────────────────────
    def facts(self, query: str = "") -> list[FactRow]:
        with self.memory.lock:
            rows = [FactRow(k, v.get("value", ""), _when(v.get("updated_at", "")))
                    for k, v in self.memory.facts.facts.items()]
        return [r for r in rows if not query or _contains(r.key + " " + r.value, query)]

    def episodes(self, query: str = "") -> list[EpisodeRow]:
        with self.memory.lock:
            rows = [EpisodeRow(e.id, e.text, e.importance, e.created_at) for e in self.memory.episodes.episodes]
        rows.sort(key=lambda r: r.created_at, reverse=True)          # 최근 것부터
        return [r for r in rows if not query or _contains(r.text, query)]

    def counts(self) -> tuple[int, int]:
        with self.memory.lock:
            return len(self.memory.facts.facts), len(self.memory.episodes.episodes)

    # ── 사실 ──────────────────────────────────────────────
    def save_fact(self, key: str, value: str, old_key: str | None = None) -> None:
        key, value = key.strip(), value.strip()
        if not key or not value:
            raise ValueError("항목 이름과 내용을 모두 넣어 주세요.")
        if len(key) > MAX_KEY:
            raise ValueError(f"항목 이름은 {MAX_KEY}글자까지 넣을 수 있어요.")
        if len(value) > MAX_VALUE:
            raise ValueError(f"내용은 {MAX_VALUE}글자까지 넣을 수 있어요.")
        with self.memory.lock:
            facts = self.memory.facts
            if key != old_key and key in facts.facts:
                raise ValueError(f"'{key}' 항목이 이미 있어요. 그 항목을 고쳐 주세요.")
            if old_key and old_key in facts.facts:
                facts.rename(old_key, key, value, self.now())
            else:
                facts.set(key, value, self.now())
            self._commit()

    def delete_fact(self, key: str) -> None:
        with self.memory.lock:
            self.memory.facts.remove(key)
            self._commit()

    # ── 일 ────────────────────────────────────────────────
    def _check_episode(self, text: str, importance: int) -> tuple[str, int]:
        text = text.strip()
        if not text:
            raise ValueError("기억할 내용을 넣어 주세요.")
        if len(text) > MAX_EPISODE:
            raise ValueError(f"내용은 {MAX_EPISODE}글자까지 넣을 수 있어요.")
        return text, max(1, min(5, int(importance)))

    def add_episode(self, text: str, importance: int = 3) -> None:
        text, importance = self._check_episode(text, importance)
        with self.memory.lock:
            self.memory.episodes.episodes.append(Episode(text=text, importance=importance, created_at=self.now()))
            self._commit()

    def update_episode(self, episode_id: str, text: str, importance: int) -> None:
        text, importance = self._check_episode(text, importance)
        with self.memory.lock:
            if self.memory.episodes.update(episode_id, text, importance) is None:
                raise ValueError("그 기억을 찾지 못했어요. 이미 지워졌을 수 있어요.")
            self._commit()

    def delete_episode(self, episode_id: str) -> None:
        with self.memory.lock:
            self.memory.episodes.remove(episode_id)
            self._commit()

    # ── 한꺼번에 ──────────────────────────────────────────
    def forget_conversation(self) -> None:
        """지금 대화 흐름(최근 몇 마디)만 잊기. 저장된 기억은 그대로."""
        with self.memory.lock:
            self.memory.short.clear()

    def clear_all(self) -> None:
        with self.memory.lock:
            self.memory.facts.facts.clear()
            self.memory.episodes.episodes.clear()
            self.memory.short.clear()
            self._commit()

    # ── "그거 잊어줘" ─────────────────────────────────────
    def find(self, query: str) -> tuple[list[FactRow], list[EpisodeRow]]:
        """잊을 후보: 이름·내용에 그 말이 들어 있거나, 내용이 충분히 비슷한 것 (최대 5개)."""
        query = query.strip()
        if not query:
            return [], []
        facts = [r for r in self.facts()
                 if _contains(r.key + " " + r.value, query) or _contains(query, r.key)
                 or similarity(query, f"{r.key} {r.value}") >= FORGET_SIMILARITY]
        scored = []
        for r in self.episodes():
            sim = 1.0 if _contains(r.text, query) else similarity(query, r.text)
            if sim >= FORGET_SIMILARITY:
                scored.append((sim, r))
        scored.sort(key=lambda x: x[0], reverse=True)
        episodes = [r for _, r in scored]
        room = MAX_FORGET
        facts = facts[:room]
        return facts, episodes[:max(0, room - len(facts))]

    def search(self, query: str, limit: int = 20) -> tuple[list[FactRow], list[EpisodeRow]]:
        """search_memory 도구용: 넓게 찾기. 빈 말이나 '전부'면 최근 것부터 전부 (limit까지)."""
        q = query.strip()
        if not q or q in ("전부", "전체", "모두", "다", "all"):
            facts, episodes = self.facts(), self.episodes()
        else:
            facts = [r for r in self.facts()
                     if _contains(r.key + " " + r.value, q) or _contains(q, r.key)
                     or similarity(q, f"{r.key} {r.value}") >= SEARCH_SIMILARITY]
            scored = [(1.0 if _contains(r.text, q) else similarity(q, r.text), r) for r in self.episodes()]
            scored = [x for x in scored if x[0] >= SEARCH_SIMILARITY]
            scored.sort(key=lambda x: x[0], reverse=True)
            episodes = [r for _, r in scored]
        facts = facts[:limit]
        return facts, episodes[:max(0, limit - len(facts))]

    def forget(self, query: str) -> tuple[list[FactRow], list[EpisodeRow]]:
        facts, episodes = self.find(query)
        if not facts and not episodes:
            return facts, episodes
        with self.memory.lock:
            for r in facts:
                self.memory.facts.remove(r.key)
            for r in episodes:
                self.memory.episodes.remove(r.id)
            self.memory.short.clear()
            self._commit()
        return facts, episodes


def describe_rows(facts: list[FactRow], episodes: list[EpisodeRow]) -> str:
    lines = [f"- {r.key}: {r.value}" for r in facts]
    lines += [f"- ({r.created_at:%Y-%m-%d}) {r.text}" for r in episodes]
    return "\n".join(lines)


def make_forget_tool(editor: MemoryEditor, on_change: Callable[[], None] = lambda: None) -> Tool:
    def describe(args: dict) -> str:
        facts, episodes = editor.find(str(args.get("query") or ""))
        if not facts and not episodes:
            return f"'{args.get('query', '')}'와 관련된 기억을 찾아봤는데 없어요."
        return f"이 기억을 지울게요 (되돌릴 수 없어요):\n{describe_rows(facts, episodes)}"

    def run(args: dict) -> str:
        query = str(args.get("query") or "").strip()
        if not query:
            raise ToolError("무엇을 잊을지 알려 주세요.")
        facts, episodes = editor.forget(query)
        if not facts and not episodes:
            return (f"'{query}'와 관련된 기억이 없어요. 기억 목록은 설정 창 '기억' 탭에서 볼 수 있어요. "
                    "이번 대화의 remember에도 담지 마세요.")
        on_change()
        return (f"{len(facts) + len(episodes)}개를 지웠어요:\n{describe_rows(facts, episodes)}\n"
                "지금 대화 흐름도 비웠어요. 이번 답의 remember에는 이 내용을 다시 담지 마세요.")

    def needs_approval(args: dict) -> bool:          # 지울 게 없으면 허락 창을 띄우지 않음
        facts, episodes = editor.find(str(args.get("query") or ""))
        return bool(facts or episodes)

    return Tool(
        name="forget_memory",
        description=("주인이 '그거 잊어줘', '내 회사 기억 지워줘', '이직 얘기는 잊어'처럼 방부의 기억을 지워 달라고 할 때 쓴다. "
                     "query에는 잊을 것의 핵심 낱말(예: '회사', '이직', '생일')을 넣는다. 지울 후보를 주인에게 보여 주고 허락받는다. "
                     "기억을 보거나 고치고 싶어 하면 open_settings로 '기억' 탭을 연다."),
        input_schema={"type": "object",
                      "properties": {"query": {"type": "string", "description": "잊을 것의 핵심 낱말"}},
                      "required": ["query"]},
        func=run, permission="approve", describe_action=describe, needs_approval=needs_approval,
    )


def make_search_memory_tool(editor: MemoryEditor) -> Tool:
    def run(args: dict) -> str:
        query = str(args.get("query") or "").strip()
        facts, episodes = editor.search(query)
        nf, ne = editor.counts()
        if not facts and not episodes:
            if not nf and not ne:
                return "저장된 기억이 하나도 없어요."
            return (f"'{query}'와 관련된 기억은 없어요 (저장된 기억: 사실 {nf}개, 일 {ne}개). "
                    "없는 내용을 지어내지 말고 모른다고 하세요.")
        head = f"찾은 기억 (저장된 것 전체: 사실 {nf}개, 일 {ne}개)"
        body = []
        if facts:
            body.append("[사실]\n" + "\n".join(f"- {r.key}: {r.value}" for r in facts))
        if episodes:
            body.append("[일]\n" + "\n".join(f"- ({r.created_at:%Y-%m-%d}) {r.text}" for r in episodes))
        return head + "\n" + "\n".join(body) + \
            "\n주인이 직접 말했거나 기억 탭에 넣은 실제 기억이에요. 이 내용을 '지어낸 것'이라고 하지 마세요."

    return Tool(
        name="search_memory",
        description=("방부가 저장해 둔 기억(사실·일)을 찾는다. 프롬프트에는 기억 일부만 보이므로, 주인이 '내 생일 알아?', "
                     "'뭐 기억하고 있어?', '내가 전에 말한 거'처럼 기억을 묻거나 확인할 때 먼저 쓴다. "
                     "query를 비우거나 '전부'로 하면 최근 것부터 전부 보여 준다."),
        input_schema={"type": "object",
                      "properties": {"query": {"type": "string", "description": "찾을 낱말 (예: '생일', '회사'). 전부 보려면 '전부'"}}},
        func=run, permission="free",
    )
