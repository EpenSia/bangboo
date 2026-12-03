"""목소리(TTS): 방부의 말소리('웅나나!', '냐옹')를 실제 소리로 낸다.

- 읽는 것은 말소리뿐이다. 뜻(한국어 자막)은 말풍선으로만 보여 준다.
  → Edge 온라인 음성을 써도 바깥으로 나가는 글은 '웅나나!' 같은 소리뿐이고, 대화 내용은 나가지 않는다.
- 엔진
  - windows : Windows 내장 음성 (SAPI). 무료·오프라인. 한국어 음성(예: Heami)이 있으면 그걸 씀.
              음 높이 조절 폭이 좁아서, 만든 WAV의 재생 속도를 올려 '높고 빠른' 캐릭터 목소리를 만든다.
  - edge    : Microsoft Edge 온라인 음성 (edge-tts 패키지). 무료·인터넷 필요·비공식. 실패하면 windows로 대신함.
- 같은 말소리가 자주 반복되므로(웅나! 웅나나!) 만든 소리 파일을 data/tts_cache에 보관해서 두 번째부터는 바로 낸다.
- Qt 없이 '소리 파일 만들기'까지만 한다. 재생은 desktop/voice.py.
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
import re
import subprocess
import sys
import threading
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from logic_core.speech import EMOTION_STYLE, VoicePack

LENGTHS = {"short": "짧게 — 첫 마디만 (추천: 빠르고 덜 시끄러워요)", "full": "길게 — 말풍선의 말소리 전체"}
ENGINES = {"windows": "Windows 내장 음성 (무료·오프라인)", "edge": "Edge 온라인 음성 (무료·인터넷 필요·더 자연스러움)"}
EDGE_VOICES = {
    "ko-KR-SunHiNeural": "선히 (여성)",
    "ko-KR-InJoonNeural": "인준 (남성)",
    "ko-KR-HyunsuMultilingualNeural": "현수 (남성, 다국어)",
}
DEFAULT_EDGE_VOICE = "ko-KR-SunHiNeural"
_EDGE_VOICE_ID = re.compile(r"^[a-z]{2,3}-[A-Za-z]{2,4}(?:-[A-Za-z]+)?-\w+Neural$")   # 예: en-US-AvaMultilingualNeural
KOREAN_LCID = "412"
MAX_SPEECH_CHARS = 40          # 말소리가 길면 앞부분만 (말풍선은 그대로)
CACHE_LIMIT = 400              # 소리 파일 최대 개수 (넘으면 오래된 것부터 지움)


class TtsError(Exception):
    """소리를 만들지 못했을 때. 메시지는 사람이 읽는 말."""


@dataclass
class TtsSettings:
    """설정 창 '목소리' 탭."""
    enabled: bool = False
    engine: str = "windows"
    voice: str = ""                 # 비우면 자동 (windows: 한국어 음성, edge: 선히)
    length: str = "short"           # short: 첫 마디만 ('웅나나!'), full: 말소리 전체
    volume: int = 80                # 0~100
    pitch: int = 0                  # 캐릭터 기본값에 더하는 높이 (-50~+50)
    speed: int = 0                  # 캐릭터 기본값에 더하는 빠르기 (-50~+50)
    mute_fullscreen: bool = True    # 게임·영상 같은 전체 화면일 때 소리 안 냄 (일정 알림은 예외)
    mute_dnd: bool = True           # 방해 금지일 때 소리 안 냄 (일정 알림은 예외)

    @classmethod
    def from_dict(cls, data: dict | None) -> TtsSettings:
        data, d = data or {}, cls()

        def num(key, lo, hi):
            try:
                return max(lo, min(hi, int(data.get(key, getattr(d, key)))))
            except (TypeError, ValueError):
                return getattr(d, key)
        engine = str(data.get("engine") or d.engine)
        return cls(
            enabled=bool(data.get("enabled", False)),
            engine=engine if engine in ENGINES else d.engine,
            voice=str(data.get("voice") or ""),
            length=str(data.get("length")) if data.get("length") in LENGTHS else d.length,
            volume=num("volume", 0, 100),
            pitch=num("pitch", -50, 50),
            speed=num("speed", -50, 50),
            mute_fullscreen=bool(data.get("mute_fullscreen", True)),
            mute_dnd=bool(data.get("mute_dnd", True)),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class VoiceStyle:
    """말소리 팩마다 어울리는 기본 높이·빠르기 (%)."""
    pitch: int
    speed: int


PACK_STYLES = {
    "bangboo": VoiceStyle(pitch=35, speed=15),    # 웅나나: 높고 통통 튀게
    "cat": VoiceStyle(pitch=45, speed=0),         # 냐옹: 아주 높게
    "dog": VoiceStyle(pitch=10, speed=10),        # 멍멍: 조금 높게
    "custom": VoiceStyle(pitch=25, speed=10),
}


@dataclass(frozen=True)
class Request:
    text: str
    engine: str
    voice: str
    pitch: int      # 최종 높이 (%)
    speed: int      # 최종 빠르기 (%)

    def key(self) -> str:
        raw = f"{self.engine}|{self.voice}|{self.pitch}|{self.speed}|{self.text}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def trim_speech(text: str, limit: int = MAX_SPEECH_CHARS) -> str:
    """말소리가 너무 길면 단어 경계에서 자른다 (웅나나! 웅나! … 열 번씩 듣지 않게)."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit + 1)
    return text[: cut if cut > 0 else limit].rstrip()


_END_MARK = re.compile(r"[!?.~]+$")
_PUNCT = re.compile(r"[!?.~]+")


def short_speech(speech: str) -> str:
    """'웅나! 웅나나! 웅웅!!' → '웅나!!' (첫 마디 + 전체의 끝 문장부호).
    종류가 적어서 미리 만들어 두기 좋고, 매번 2~3초씩 떠들지 않는다."""
    words = [w for w in (_PUNCT.sub("", t) for t in speech.split()) if w]
    if not words:
        return ""
    m = _END_MARK.search(speech.strip())
    return words[0] + (m.group(0) if m else "!")


def warmup_texts(pack: VoicePack) -> list[str]:
    """짧게 모드에서 나올 수 있는 말소리 전부 (미리 만들어 두면 처음부터 바로 들림)."""
    if pack.silent:
        return []
    max_n = max(s["max_stretch"] for s in EMOTION_STYLE.values())
    words = [pack.start + pack.end] if not pack.stretch else [
        pack.start + pack.stretch * n + pack.end for n in range(pack.min_stretch, max(pack.min_stretch, max_n) + 1)]
    words += [w for w in pack.extras if w not in words]
    ends = []
    for e in [s["end"] for s in EMOTION_STYLE.values()] + ["?"]:
        if e not in ends:
            ends.append(e)
    return [w + e for w in words for e in ends]


def make_request(speech: str, pack_id: str, settings: TtsSettings) -> Request | None:
    """말소리 + 캐릭터 + 설정 → 무엇을 어떻게 만들지. 소리낼 게 없으면 None."""
    text = trim_speech(short_speech(speech) if settings.length == "short" else speech)
    if not text or not any(ch.isalnum() for ch in text):
        return None
    style = PACK_STYLES.get(pack_id, PACK_STYLES["custom"])
    return Request(
        text=text,
        engine=settings.engine,
        voice=settings.voice,
        pitch=max(-50, min(100, style.pitch + settings.pitch)),
        speed=max(-50, min(100, style.speed + settings.speed)),
    )


# ── Windows 내장 음성 (SAPI) ──────────────────────────────
_PS_SPEAK = r"""
$ErrorActionPreference = 'Stop'
$v = New-Object -ComObject SAPI.SpVoice
$want = $env:BANGBOO_TTS_VOICE
$pick = $null
foreach ($t in $v.GetVoices()) {
  $d = $t.GetDescription()
  if ($want) { if ($d -eq $want) { $pick = $t; break } }
  elseif (-not $pick -and (($t.GetAttribute('Language') -split ';') -contains '412')) { $pick = $t }
}
if ($want -and -not $pick) { throw "VOICE_NOT_FOUND" }
if ($pick) { $v.Voice = $pick }
$fmt = New-Object -ComObject SAPI.SpAudioFormat
$fmt.Type = 22
$s = New-Object -ComObject SAPI.SpFileStream
$s.Format = $fmt
$s.Open($env:BANGBOO_TTS_OUT, 3, $false)
$v.AudioOutputStream = $s
$v.Volume = 100
[void]$v.Speak($env:BANGBOO_TTS_XML, 8)
$s.Close()
"""

_PS_VOICES = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$v = New-Object -ComObject SAPI.SpVoice
foreach ($t in $v.GetVoices()) { "$($t.GetAttribute('Language'))`t$($t.GetDescription())" }
"""

Runner = Callable[..., subprocess.CompletedProcess]


def _powershell(script: str, env: dict | None = None, runner: Runner | None = None, timeout: int = 20):
    if sys.platform != "win32" and runner is None:
        raise TtsError("Windows 내장 음성은 Windows에서만 쓸 수 있어요.")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")   # 따옴표·한글 깨짐 없이 전달
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]
    run = runner or subprocess.run
    try:
        return run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout,
                   env={**os.environ, **(env or {})}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise TtsError(f"Windows 음성을 부르지 못했어요 ({type(e).__name__}).") from e


def sapi_xml(text: str, speed: int) -> str:
    """SAPI XML. 높이는 WAV 재생 속도로 올리므로 여기서는 빠르기만 (-10~10)."""
    rate = max(-10, min(10, round(speed / 10)))
    return f'<rate absspeed="{rate}">{html.escape(text, quote=False)}</rate>'


def pitch_factor(pitch: int) -> float:
    """높이(%) → WAV 재생 속도 배율. +35% → 1.35배 (조금 빨라지기도 함: 캐릭터다운 소리)."""
    return max(0.7, min(2.0, 1 + pitch / 100))


def shift_wav(path: Path, factor: float) -> None:
    """WAV의 재생 속도(샘플레이트)를 바꿔 목소리를 높게(빠르게) 만든다. 소리 데이터는 그대로."""
    if abs(factor - 1) < 0.01:
        return
    with wave.open(str(path), "rb") as src:
        params = src.getparams()
        frames = src.readframes(src.getnframes())
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as dst:
        dst.setnchannels(params.nchannels)
        dst.setsampwidth(params.sampwidth)
        dst.setframerate(int(params.framerate * factor))
        dst.writeframes(frames)
    tmp.replace(path)


class WindowsEngine:
    suffix = ".wav"

    def __init__(self, runner: Runner | None = None):
        self.runner = runner

    def synthesize(self, req: Request, out: Path) -> None:
        env = {"BANGBOO_TTS_VOICE": req.voice, "BANGBOO_TTS_OUT": str(out), "BANGBOO_TTS_XML": sapi_xml(req.text, req.speed)}
        done = _powershell(_PS_SPEAK, env, self.runner)
        if done.returncode != 0 or not out.exists() or out.stat().st_size < 100:
            err = (done.stderr or b"").decode("utf-8", "replace") if isinstance(done.stderr, bytes) else str(done.stderr or "")
            if "VOICE_NOT_FOUND" in err:
                raise TtsError(f"'{req.voice}' 음성을 찾지 못했어요. 설정 창 '목소리' 탭에서 다시 골라 주세요.")
            if req.voice:
                raise TtsError(f"'{req.voice}' 음성으로 소리를 만들지 못했어요. 한국어가 아닌 음성은 말소리(한글)를 "
                               "읽지 못할 수 있어요. 음성을 '자동 (한국어 음성)'으로 바꿔 보세요.")
            raise TtsError("Windows 음성으로 소리를 만들지 못했어요.")
        shift_wav(out, pitch_factor(req.pitch))

    def voices(self) -> list[tuple[str, bool]]:
        """[(음성 이름, 한국어인지)] — 설정 창 목록용."""
        done = _powershell(_PS_VOICES, runner=self.runner)
        out = done.stdout.decode("utf-8", "replace") if isinstance(done.stdout, bytes) else str(done.stdout or "")
        result = []
        for line in out.splitlines():
            lang, _, name = line.partition("\t")
            if name.strip():
                result.append((name.strip(), KOREAN_LCID in lang.lower().split(";")))
        return result


# ── Edge 온라인 음성 ──────────────────────────────────────
class EdgeEngine:
    suffix = ".mp3"

    def __init__(self, module=None):
        self.module = module          # 테스트에서 가짜 edge_tts를 넣음

    def _edge(self):
        if self.module is not None:
            return self.module
        try:
            from logic_core.imports import heavy_import
            with heavy_import():
                import edge_tts
        except ImportError as e:
            raise TtsError("Edge 음성을 쓰려면 edge-tts 패키지가 필요해요 (pip install edge-tts).") from e
        return edge_tts

    def voices(self) -> list[tuple[str, str]]:
        """Edge에서 실제로 쓸 수 있는 음성 중 한국어를 말할 수 있는 것: 한국어 음성 + 다국어(Multilingual) 음성.
        [(음성 ID, 보여 줄 이름)] — 한국어 음성이 먼저."""
        import asyncio
        edge = self._edge()
        try:
            raw = asyncio.run(edge.list_voices())
        except Exception as e:   # 인터넷 끊김 등
            raise TtsError(f"Edge 음성 목록을 받지 못했어요 ({type(e).__name__}).") from e
        return edge_voice_choices(raw)

    def synthesize(self, req: Request, out: Path) -> None:
        import asyncio
        edge = self._edge()
        voice = req.voice if _EDGE_VOICE_ID.match(req.voice or "") else DEFAULT_EDGE_VOICE
        comm = edge.Communicate(req.text, voice, rate=f"{req.speed:+d}%", pitch=f"{round(req.pitch * 1.5):+d}Hz")
        try:
            asyncio.run(comm.save(str(out)))
        except Exception as e:   # 인터넷 끊김, 서비스 변경, 이 음성이 못 읽는 말 등
            out.unlink(missing_ok=True)
            name = type(e).__name__
            if "NoAudio" in name or "BeforeAudio" in name:
                raise TtsError(f"'{voice}' 음성이 이 말소리를 읽지 못했어요 ({name}). "
                               "다국어 음성이면 한국어 음성(선히·인준)으로 바꿔 보세요.") from e
            raise TtsError(f"Edge 음성에 연결하지 못했어요 ({name}).") from e
        if not out.exists() or out.stat().st_size < 100:
            out.unlink(missing_ok=True)
            raise TtsError("Edge 음성이 빈 소리를 돌려줬어요.")


GENDER_KO = {"Female": "여성", "Male": "남성"}


def edge_voice_choices(raw: list[dict]) -> list[tuple[str, str]]:
    """edge_tts.list_voices() 결과 → 한국어를 말할 수 있는 음성 목록.
    다국어(Multilingual) 음성은 원래 언어가 달라도 한국어를 읽을 수 있다 (억양이 조금 다를 수 있음)."""
    korean, multi = [], []
    for v in raw:
        vid = str(v.get("ShortName") or "")
        if not _EDGE_VOICE_ID.match(vid):
            continue
        locale = str(v.get("Locale") or "")
        gender = GENDER_KO.get(str(v.get("Gender")), "")
        if locale.lower().startswith("ko-"):
            label = EDGE_VOICES.get(vid) or f"{_short_name(vid)} ({gender})"
            korean.append((vid, label))
        elif "Multilingual" in vid:
            multi.append((vid, f"{_short_name(vid)} ({gender}, {locale} 다국어·실험적)"))
    korean.sort(key=lambda x: (x[0] != DEFAULT_EDGE_VOICE, x[1]))
    multi.sort(key=lambda x: x[1])
    return korean + multi


def _short_name(vid: str) -> str:
    """'en-US-AvaMultilingualNeural' → 'Ava'"""
    name = vid.rsplit("-", 1)[-1].removesuffix("Neural").replace("Multilingual", "")
    return name or vid


# ── 만들기 + 보관 ─────────────────────────────────────────
class Synthesizer:
    def __init__(self, cache_dir: str | Path = "data/tts_cache", engines: dict | None = None,
                 log: Callable[[str], None] | None = None):
        self.cache_dir = Path(cache_dir)
        self.engines = engines or {"windows": WindowsEngine(), "edge": EdgeEngine()}
        self.log = log or (lambda msg: None)
        self.lock = threading.Lock()

    def synthesize(self, req: Request) -> Path:
        """소리 파일 경로를 돌려준다. 이미 만든 적 있으면 보관해 둔 걸 바로. Edge가 안 되면 Windows로 대신."""
        try:
            return self._make(req)
        except TtsError as e:
            if req.engine == "edge":
                self.log(f"Edge 음성 실패, Windows 음성으로 대신함: {e}")
                return self._make(Request(req.text, "windows", "", req.pitch, req.speed))
            raise

    def _make(self, req: Request) -> Path:
        engine = self.engines.get(req.engine)
        if engine is None:
            raise TtsError(f"모르는 음성 엔진이에요: {req.engine}")
        path = self.cache_dir / f"{req.key()}{engine.suffix}"
        if path.exists() and path.stat().st_size > 100:
            path.touch()                      # 최근에 쓴 것 = 오래 남김
            return path
        with self.lock:                       # 같은 소리를 두 스레드가 동시에 만들지 않게
            if path.exists() and path.stat().st_size > 100:
                return path
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.stem + ".part" + engine.suffix)
            try:
                engine.synthesize(req, tmp)
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
            self._prune()
        return path

    def warm(self, reqs: list[Request], cancelled: Callable[[], bool] = lambda: False) -> int:
        """말소리를 미리 만들어 둔다 (배경 스레드에서). 이미 있으면 건너뜀. 연달아 실패하면(인터넷 끊김 등) 멈춤.
        Edge가 안 될 때 Windows로 대신 만들지는 않는다 (미리 만들기는 실제 고른 음성으로만)."""
        made = fails = 0
        for req in reqs:
            if cancelled():
                break
            engine = self.engines.get(req.engine)
            if engine is None:
                break
            if (self.cache_dir / f"{req.key()}{engine.suffix}").exists():
                continue
            try:
                self._make(req)
                made += 1
                fails = 0
            except TtsError as e:
                fails += 1
                if fails >= 3:
                    self.log(f"말소리 미리 만들기를 멈춤: {e}")
                    break
        return made

    def _prune(self) -> None:
        files = sorted((p for p in self.cache_dir.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime)
        for old in files[: max(0, len(files) - CACHE_LIMIT)]:
            old.unlink(missing_ok=True)

    def clear(self) -> int:
        if not self.cache_dir.exists():
            return 0
        n = 0
        for p in self.cache_dir.iterdir():
            if p.is_file():
                p.unlink(missing_ok=True)
                n += 1
        return n


def should_speak(settings: TtsSettings, *, fullscreen: bool, dnd: bool, alarm: bool = False) -> bool:
    """지금 소리를 낼지. 일정 알림(주인이 부탁한 것)은 전체 화면·방해 금지여도 소리를 낸다."""
    if not settings.enabled or settings.volume <= 0:
        return False
    if alarm:
        return True
    if settings.mute_fullscreen and fullscreen:
        return False
    if settings.mute_dnd and dnd:
        return False
    return True
