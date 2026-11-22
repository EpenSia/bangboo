"""방부 말투 생성기.

LLM은 자막(subtitle)과 감정(emotion)만 정하고,
'웅'과 '나'로 된 방부 말(speech)은 코드가 규칙대로 만든다.
→ 말투가 항상 일정하고, 같은 자막에는 늘 같은 소리가 나온다.
"""

import hashlib
import random

# 감정별 말투 규칙
EMOTION_STYLE = {
    "neutral":  {"max_na": 2, "end": "!",   "join": " "},
    "happy":    {"max_na": 3, "end": "!",   "join": " "},
    "excited":  {"max_na": 4, "end": "!!",  "join": "! "},
    "sad":      {"max_na": 1, "end": "...", "join": "... "},
    "angry":    {"max_na": 1, "end": "!!",  "join": "!! "},
    "confused": {"max_na": 2, "end": "?",   "join": "? "},
    "sleepy":   {"max_na": 1, "end": "...", "join": "~ "},
}


def _make_word(rng: random.Random, max_na: int) -> str:
    """'웅' + '나' 1~max_na개. 가끔 '웅웅'도 섞는다."""
    if rng.random() < 0.1:
        return "웅웅"
    return "웅" + "나" * rng.randint(1, max_na)


def make_speech(subtitle: str, emotion: str = "neutral") -> str:
    style = EMOTION_STYLE.get(emotion, EMOTION_STYLE["neutral"])

    # 같은 자막 + 감정이면 항상 같은 결과가 나오게 시드 고정
    seed = hashlib.md5(f"{emotion}:{subtitle}".encode()).hexdigest()
    rng = random.Random(seed)

    # 자막 길이에 비례해 1~4단어
    n_words = max(1, min(4, len(subtitle) // 10 + 1))
    words = [_make_word(rng, style["max_na"]) for _ in range(n_words)]

    # 질문이면 감정과 상관없이 끝을 '?'로
    end = "?" if subtitle.rstrip().endswith("?") else style["end"]
    return style["join"].join(words) + end


if __name__ == "__main__":
    samples = [
        ("안녕!", "happy"),
        ("주인님, 오늘 일정이 세 개 남았어요!", "excited"),
        ("오늘 하루 종일 나 안 불렀잖아...", "sad"),
        ("그거 내 간식이었는데!", "angry"),
        ("방금 뭐라고 했어요?", "confused"),
        ("배터리가 얼마 안 남았어요...", "sleepy"),
        ("회의 10분 전이에요.", "neutral"),
    ]
    for subtitle, emotion in samples:
        print(f"[{emotion:8}] {make_speech(subtitle, emotion):24} ({subtitle})")
