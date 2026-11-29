"""말소리 생성기 (웅나, 냐옹, 멍멍 … 또는 말소리 없음).

LLM은 자막(subtitle)과 감정(emotion)만 정하고,
'웅나나!' 같은 말소리(speech)는 코드가 '말소리 팩' 규칙대로 만든다.
→ 말투가 항상 일정하고, 같은 자막에는 늘 같은 소리가 나온다.

말소리 팩 = 시작 + 늘임×N + 끝
  방부   : 웅 + 나×(1~)      → 웅나, 웅나나, 웅나나나
  고양이 : 냐 + 아×(0~) + 옹 → 냐옹, 냐아옹, 냐아아옹
  강아지 : 멍 + 멍×(0~)      → 멍, 멍멍, 멍멍멍
  사람   : 말소리 없음 (자막만 보여 줌)
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

# 감정별 규칙: 늘임 최대 횟수, 끝 문장부호, 단어 사이 구분
EMOTION_STYLE = {
    "neutral":  {"max_stretch": 2, "end": "!",   "join": " "},
    "happy":    {"max_stretch": 3, "end": "!",   "join": " "},
    "excited":  {"max_stretch": 4, "end": "!!",  "join": "! "},
    "sad":      {"max_stretch": 1, "end": "...", "join": "... "},
    "angry":    {"max_stretch": 1, "end": "!!",  "join": "!! "},
    "confused": {"max_stretch": 2, "end": "?",   "join": "? "},
    "sleepy":   {"max_stretch": 1, "end": "...", "join": "~ "},
}


@dataclass(frozen=True)
class VoicePack:
    id: str
    label: str
    start: str = ""
    stretch: str = ""
    end: str = ""
    min_stretch: int = 1
    extras: tuple[str, ...] = field(default_factory=tuple)   # 가끔 섞는 특별한 소리
    extra_rate: float = 0.1

    @property
    def silent(self) -> bool:
        return not self.start


VOICE_PACKS: dict[str, VoicePack] = {
    "bangboo": VoicePack("bangboo", "방부 (웅나)", start="웅", stretch="나", min_stretch=1, extras=("웅웅",)),
    "cat": VoicePack("cat", "고양이 (냐옹)", start="냐", stretch="아", end="옹", min_stretch=0, extras=("냥", "미야옹")),
    "dog": VoicePack("dog", "강아지 (멍멍)", start="멍", stretch="멍", min_stretch=0, extras=("왈", "끼잉")),
    "none": VoicePack("none", "사람처럼 말하기 (말소리 없음)"),
}
DEFAULT_VOICE = "bangboo"
MAX_SYLLABLE_LEN = 3   # 직접 만드는 말소리의 칸당 최대 글자 수


def custom_voice(start: str, stretch: str = "", end: str = "") -> VoicePack:
    """사용자가 직접 만드는 말소리. 예: 삐 + 요 → 삐요, 삐요요"""
    start, stretch, end = start.strip(), stretch.strip(), end.strip()
    if not start:
        raise ValueError("시작 소리는 꼭 있어야 해요.")
    for part in (start, stretch, end):
        if len(part) > MAX_SYLLABLE_LEN:
            raise ValueError(f"소리는 칸마다 {MAX_SYLLABLE_LEN}글자까지 넣을 수 있어요.")
    return VoicePack("custom", "직접 만들기", start=start, stretch=stretch, end=end,
                     min_stretch=1 if stretch else 0)


def _make_word(rng: random.Random, pack: VoicePack, max_stretch: int) -> str:
    if pack.extras and rng.random() < pack.extra_rate:
        return rng.choice(pack.extras)
    if not pack.stretch:
        return pack.start + pack.end
    n = rng.randint(pack.min_stretch, max(pack.min_stretch, max_stretch))
    return pack.start + pack.stretch * n + pack.end


def make_speech(subtitle: str, emotion: str = "neutral", pack: VoicePack | None = None) -> str:
    """자막 + 감정 → 말소리. 말소리 없는 팩이면 빈 문자열."""
    pack = pack or VOICE_PACKS[DEFAULT_VOICE]
    if pack.silent:
        return ""
    style = EMOTION_STYLE.get(emotion, EMOTION_STYLE["neutral"])

    # 같은 자막 + 감정 + 말소리면 항상 같은 결과가 나오게 시드 고정
    seed = hashlib.md5(f"{pack.id}:{pack.start}{pack.stretch}{pack.end}:{emotion}:{subtitle}".encode()).hexdigest()
    rng = random.Random(seed)

    # 자막 길이에 비례해 1~4단어
    n_words = max(1, min(4, len(subtitle) // 10 + 1))
    words = [_make_word(rng, pack, style["max_stretch"]) for _ in range(n_words)]

    # 질문이면 감정과 상관없이 끝을 '?'로
    end = "?" if subtitle.rstrip().endswith("?") else style["end"]
    return style["join"].join(words) + end


if __name__ == "__main__":
    samples = [
        ("안녕!", "happy"),
        ("주인님, 오늘 일정이 세 개 남았어요!", "excited"),
        ("오늘 하루 종일 나 안 불렀잖아...", "sad"),
        ("방금 뭐라고 했어요?", "confused"),
    ]
    for pack in [*VOICE_PACKS.values(), custom_voice("삐", "요")]:
        print(f"\n[{pack.label}]")
        for subtitle, emotion in samples:
            print(f"  [{emotion:8}] {make_speech(subtitle, emotion, pack) or '(말소리 없음)':24} ({subtitle})")
