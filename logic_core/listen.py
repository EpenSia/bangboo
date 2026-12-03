"""음성 명령: "방부야, 오늘 날씨 알려줘" (시리처럼 이름을 불러서 말 걸기).

흐름
  마이크 → [소리 감지] 말소리 구간만 잘라냄 → [Whisper] 글자로 → [호출어 확인] '방부야'로 시작하면 명령
- 마이크는 늘 켜 두지만, 조용할 때는 소리 크기만 재므로 CPU를 거의 쓰지 않는다.
- 글자로 바꾸는 건 PC 안에서(faster-whisper). 목소리는 밖으로 나가지 않고, 녹음 파일도 남기지 않는다.
- 호출어는 기본이 캐릭터 이름. Whisper가 '방보야'처럼 조금 다르게 적어도 알아듣게 자모 단위로 비교한다.
- "방부야"만 부르면 대답하고, 몇 초 동안은 호출어 없이 다음 말을 듣는다.
- Qt 없이 여기까지. 마이크·스레드는 desktop/listen.py.
"""

from __future__ import annotations

import math
import re
import threading
from array import array
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

SAMPLE_RATE = 16000
MODELS = {
    "base": "기본 (약 150MB, 빠름, 가끔 잘못 알아들음)",
    "small": "추천 (약 500MB, 1~3초, 한국어를 꽤 잘 알아들음)",
    "medium": "정확 (약 1.5GB, 느림, 빠른 PC용)",
}
DEFAULT_MODEL = "small"
MODEL_DIR = Path("data/whisper_models")


@dataclass
class ListenSettings:
    """설정 창 '음성 명령' 탭."""
    enabled: bool = False
    wake_words: list[str] = field(default_factory=list)   # 비우면 캐릭터 이름
    model: str = DEFAULT_MODEL
    sensitivity: int = 50          # 0~100, 높을수록 작은 소리도 말로 봄
    follow_up: int = 8             # 이름만 부른 뒤 호출어 없이 듣는 시간(초)
    pause_fullscreen: bool = False # 게임·영상 중에는 듣지 않기 (CPU 아끼기)

    @classmethod
    def from_dict(cls, data: dict | None) -> ListenSettings:
        data, d = data or {}, cls()
        words = data.get("wake_words") or []
        if isinstance(words, str):
            words = words.split(",")

        def num(key, lo, hi):
            try:
                return max(lo, min(hi, int(data.get(key, getattr(d, key)))))
            except (TypeError, ValueError):
                return getattr(d, key)
        return cls(
            enabled=bool(data.get("enabled", False)),
            wake_words=clean_wake_words(words),
            model=data.get("model") if data.get("model") in MODELS else d.model,
            sensitivity=num("sensitivity", 0, 100),
            follow_up=num("follow_up", 3, 30),
            pause_fullscreen=bool(data.get("pause_fullscreen", False)),
        )

    def to_dict(self) -> dict:
        return asdict(self)

    def effective_wake_words(self, character_name: str) -> list[str]:
        return self.wake_words or clean_wake_words([character_name]) or ["방부"]


# ── 호출어 ────────────────────────────────────────────────
VOCATIVES = ("야", "아", "님", "씨", "여", "이")   # 방부야, 방부님 …
FILLERS = {"어", "저기", "야", "헤이", "hey", "음", "그", "자", "오케이", "ok", "okay", "하이", "hi"}
MIN_SIMILARITY = 0.75


def clean_wake_words(words) -> list[str]:
    """공백·문장부호를 정리하고, 너무 짧은(1글자) 호출어는 뺀다 (아무 말에나 반응하지 않게)."""
    out = []
    for w in words:
        w = re.sub(r"[^가-힣A-Za-z0-9]", "", str(w)).lower()
        for v in VOCATIVES:                      # '방부야'로 적어도 '방부'로
            if len(w) > 2 and w.endswith(v):
                w = w[:-1]
                break
        if len(w) >= 2 and w not in out:
            out.append(w)
    return out[:5]


def wake_word_problem(word: str) -> str | None:
    """설정 창에서 쓸 수 없는 호출어면 이유를 돌려준다."""
    if not clean_wake_words([word]):
        return "호출어는 두 글자 이상이어야 해요 (한 글자는 아무 말에나 반응할 수 있어요)."
    return None


def _jamo(text: str) -> list[str]:
    """'방부' → ['ㅂ','ㅏ','ㅇ','ㅂ','ㅜ'] 처럼 자모로 (받침 없으면 생략). 한글이 아니면 글자 그대로."""
    out = []
    for ch in text:
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            out += [chr(0x1100 + code // 588), chr(0x1161 + code % 588 // 28)]
            if code % 28:
                out.append(chr(0x11A7 + code % 28))
        else:
            out.append(ch)
    return out


def similarity(a: str, b: str) -> float:
    """자모 단위 편집 거리로 0~1 (1이면 같음). '방부'와 '방보'는 0.8."""
    x, y = _jamo(a), _jamo(b)
    if not x or not y:
        return 0.0
    prev = list(range(len(y) + 1))
    for i, cx in enumerate(x, 1):
        cur = [i]
        for j, cy in enumerate(y, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (cx != cy)))
        prev = cur
    return 1 - prev[-1] / max(len(x), len(y))


def _matches(candidate: str, wake: str) -> bool:
    options = [candidate]
    for v in VOCATIVES:
        if candidate.endswith(v) and len(candidate) > len(wake):
            options.append(candidate[:-1])
    return any(similarity(o, wake) >= MIN_SIMILARITY for o in options)


_TOKEN = re.compile(r"[가-힣A-Za-z0-9]+")


def split_wake(text: str, wake_words: list[str]) -> tuple[bool, str]:
    """'방부야, 날씨 알려줘.' → (True, '날씨 알려줘'). 호출어로 시작하지 않으면 (False, '')."""
    tokens = list(_TOKEN.finditer(text))
    if not tokens:
        return False, ""
    starts = [0]
    if tokens[0].group().lower() in FILLERS and len(tokens) > 1:   # "어, 방부야" / "헤이 방부"
        starts.append(1)
    for wake in wake_words:
        for s in starts:
            for k in (1, 2):                     # Whisper가 '방 부야'처럼 띄어 쓰기도 함
                if s + k > len(tokens):
                    break
                cand = "".join(t.group() for t in tokens[s:s + k]).lower()
                if _matches(cand, wake):
                    rest = text[tokens[s + k - 1].end():].strip(" \t,.!?~·…")
                    return True, rest
    return False, ""


# Whisper가 조용하거나 잡음일 때 지어내는 단골 문장 (호출어 없이 듣는 동안에만 걸러냄)
_HALLUCINATIONS = re.compile(
    r"(시청\s*해\s*주셔서|구독|좋아요\s*(와|랑|부탁)|자막\s*(제공|by)|다음\s*영상|MBC|KBS|SBS|뉴스\s*\S+입니다|^감사합니다\.?$|^네\.?$|^음+\.?$)",
    re.IGNORECASE,
)


def looks_like_noise(text: str) -> bool:
    t = text.strip()
    return len(_TOKEN.findall(t)) == 0 or bool(_HALLUCINATIONS.search(t))


@dataclass(frozen=True)
class Heard:
    kind: str        # "wake": 이름만 부름 → 대답하고 기다림, "command": 할 말
    text: str = ""


class WakeController:
    """들은 글자 → 할 일. 이름만 부르면 follow_up초 동안 호출어 없이 다음 말을 듣는다."""

    def __init__(self, wake_words: Callable[[], list[str]], follow_up: Callable[[], float] = lambda: 8.0):
        self.wake_words = wake_words
        self.follow_up = follow_up
        self.armed_until: float | None = None

    @property
    def armed(self) -> bool:
        return self.armed_until is not None

    def handle(self, text: str, now: float) -> Heard | None:
        text = " ".join(text.split())
        if not text:
            return None
        matched, rest = split_wake(text, self.wake_words())
        if matched:
            if len(_TOKEN.findall(rest)) == 0:
                self.armed_until = now + self.follow_up()
                return Heard("wake")
            self.armed_until = None
            return Heard("command", rest)
        if self.armed_until is not None:
            if now > self.armed_until:
                self.armed_until = None
                return None
            if looks_like_noise(text):
                return None
            self.armed_until = None
            return Heard("command", text.strip(" ,.~"))
        return None

    def cancel(self) -> None:
        self.armed_until = None


# ── 소리 감지 (말소리 구간 잘라내기) ──────────────────────
class SpeechDetector:
    """16kHz·16비트·모노 소리를 받아서, 말소리 한 덩어리가 끝날 때마다 그 구간을 돌려준다.

    주변 소음 크기를 계속 따라가며(적응형) 그보다 충분히 큰 소리가 이어지면 말로 본다.
    """
    FRAME = 480                  # 30ms
    PRE_ROLL = 10                # 말 시작 전 0.3초도 같이 (첫 글자가 잘리지 않게)
    END_SILENCE = 25             # 0.75초 조용하면 말 끝
    MIN_SPEECH = 10              # 0.3초보다 짧으면 버림 (기침, 탁 소리)
    MAX_SPEECH = 500             # 15초가 넘으면 거기서 자름
    CALIBRATE = 33               # 켠 뒤 1초는 주변 소음만 잼

    def __init__(self, sensitivity: int = 50):
        self.set_sensitivity(sensitivity)
        self.noise = 200.0
        self._frames = 0
        self._buf = bytearray()
        self._pre: list[bytes] = []
        self._speech: list[bytes] = []
        self._loud = 0
        self._quiet = 0
        self.level = 0.0         # 지금 소리 크기 (0~1, 설정 창 표시용). 0.5 = 말로 알아듣는 기준

    def set_sensitivity(self, sensitivity: int) -> None:
        s = max(0, min(100, sensitivity)) / 100
        self.ratio = 4.0 - 2.5 * s              # 민감할수록 소음 대비 작은 소리도 말로 봄
        # 아주 조용한 방에서 숨소리에 반응하지 않게 하는 최소 크기. 마이크마다 입력 크기가 크게 달라서
        # (작은 마이크는 말소리가 300 안팎) 낮게 잡고, 실제 기준은 주변 소음 × ratio가 정한다.
        self.min_level = 300 - 250 * s

    @property
    def threshold(self) -> float:
        """지금 '말소리'로 보는 최소 크기."""
        return max(self.min_level, self.noise * self.ratio)

    def reset(self) -> None:
        self._buf.clear()
        self._pre.clear()
        self._speech.clear()
        self._loud = self._quiet = 0

    @property
    def in_speech(self) -> bool:
        return bool(self._speech)

    def feed(self, pcm: bytes) -> list[bytes]:
        self._buf += pcm
        out = []
        step = self.FRAME * 2
        while len(self._buf) >= step:
            frame = bytes(self._buf[:step])
            del self._buf[:step]
            done = self._frame(frame)
            if done:
                out.append(done)
        return out

    def _frame(self, frame: bytes) -> bytes | None:
        samples = array("h", frame)
        rms = math.sqrt(sum(x * x for x in samples) / len(samples))
        self._frames += 1
        if self._frames <= self.CALIBRATE:                       # 처음 1초: 주변 소음 크기만 잼
            self.noise = rms if self._frames == 1 else self.noise * 0.8 + rms * 0.2
            self._pre.append(frame)
            del self._pre[:-self.PRE_ROLL]
            return None
        # 소음 크기 따라가기: 작아지면 빨리, 커지면 천천히 (말소리는 들쭉날쭉해서 기준을 끌어올리지 못하지만
        # 선풍기·에어컨처럼 계속되는 소리는 몇 초 뒤 기준이 되어 '끝나지 않는 말'이 되지 않음)
        if rms < self.noise:
            self.noise = self.noise * 0.9 + rms * 0.1
        else:
            self.noise = self.noise * 0.995 + rms * 0.005
        loud = rms > self.threshold
        self.level = min(1.0, rms / (2 * self.threshold))       # 막대 절반 = 기준 (넘으면 말로 봄)
        if not self._speech:
            self._pre.append(frame)
            if len(self._pre) > self.PRE_ROLL:
                self._pre.pop(0)
            self._loud = self._loud + 1 if loud else 0
            if self._loud >= 3:                                  # 0.09초 이상 큰 소리 → 말 시작
                self._speech = list(self._pre)
                self._pre.clear()
                self._quiet = 0
            return None
        self._speech.append(frame)
        self._quiet = 0 if loud else self._quiet + 1
        if self._quiet >= self.END_SILENCE or len(self._speech) >= self.MAX_SPEECH:
            speech, self._speech = self._speech, []
            voiced = len(speech) - self.PRE_ROLL - self._quiet      # 앞뒤 조용한 부분을 뺀 말 길이
            self._loud = self._quiet = 0
            if voiced < self.MIN_SPEECH:
                return None
            return b"".join(speech)
        return None


# ── 소리 형식 맞추기 ──────────────────────────────────────
def to_mono16k(data: bytes, rate: int, channels: int, sample_format: str) -> bytes:
    """마이크가 16kHz·모노·16비트를 못 주면(보통 48kHz 스테레오) 맞춰서 바꾼다.
    sample_format: 'int16' | 'int32' | 'float' | 'uint8'"""
    if rate == SAMPLE_RATE and channels == 1 and sample_format == "int16":
        return data
    import numpy as np
    dtype = {"int16": np.int16, "int32": np.int32, "float": np.float32, "uint8": np.uint8}[sample_format]
    x = np.frombuffer(data[: len(data) - len(data) % (np.dtype(dtype).itemsize * channels)], dtype=dtype)
    x = x.astype(np.float32)
    if sample_format == "int16":
        x /= 32768
    elif sample_format == "int32":
        x /= 2147483648
    elif sample_format == "uint8":
        x = (x - 128) / 128
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    if rate != SAMPLE_RATE and len(x):
        n = int(len(x) * SAMPLE_RATE / rate)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x)
    return (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()


# ── 글자로 바꾸기 (Whisper) ───────────────────────────────
class ListenError(Exception):
    """사람이 읽는 말."""


class WhisperTranscriber:
    """faster-whisper로 PC 안에서 한국어 받아쓰기. 모델은 처음 쓸 때 data/whisper_models에 한 번 내려받는다."""

    def __init__(self, model: str = DEFAULT_MODEL, model_dir: Path = MODEL_DIR, loader=None):
        self.model_name = model
        self.model_dir = Path(model_dir)
        self.loader = loader          # 테스트용: (모델 이름, 폴더) → 모델
        self._model = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        """오래 걸릴 수 있음(처음엔 내려받기). 배경 스레드에서 부른다."""
        with self._lock:
            if self._model is not None:
                return
            if self.loader is not None:
                self._model = self.loader(self.model_name, self.model_dir)
                return
            try:
                from logic_core.imports import heavy_import
                with heavy_import():
                    from faster_whisper import WhisperModel
            except ImportError as e:
                raise ListenError("음성 명령을 쓰려면 faster-whisper 패키지가 필요해요 (pip install faster-whisper).") from e
            self.model_dir.mkdir(parents=True, exist_ok=True)
            try:
                self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                           download_root=str(self.model_dir))
            except Exception as e:   # 내려받기 실패(인터넷), 디스크 부족 등
                raise ListenError(f"음성 인식 모델을 준비하지 못했어요 ({type(e).__name__}). "
                                  "처음 한 번은 인터넷이 필요해요.") from e

    def transcribe(self, pcm: bytes, hint: str = "") -> str:
        self.load()
        import numpy as np
        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
        segments, _info = self._model.transcribe(
            audio, language="ko", beam_size=1, vad_filter=False, condition_on_previous_text=False,
            initial_prompt=hint or None,            # 예: "방부야, 오늘 날씨 알려줘." → 호출어를 더 잘 알아들음
        )
        parts = []
        for seg in segments:
            # Whisper 자체 규칙과 같게: '말이 아닐 확률 높음' 그리고 '자신 없음'일 때만 버림
            if getattr(seg, "no_speech_prob", 0) > 0.6 and getattr(seg, "avg_logprob", 0) < -1.0:
                continue
            parts.append(seg.text.strip())
        return " ".join(p for p in parts if p)


def prompt_hint(wake_words: list[str]) -> str:
    """Whisper에게 호출어가 나올 수 있다고 알려 주는 짧은 예시 문장."""
    return " ".join(f"{w}야, 오늘 날씨 알려줘." for w in wake_words[:2])
