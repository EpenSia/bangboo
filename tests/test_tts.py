"""목소리(TTS) 테스트: 설정, 요청 만들기, Windows·Edge 엔진(가짜), 보관(캐시), 소리 낼지 판단."""

import base64
import subprocess
import wave
from pathlib import Path

import pytest

from logic_core.settings import Settings
from logic_core.tts import (
    CACHE_LIMIT, EdgeEngine, Request, Synthesizer, TtsError, TtsSettings, WindowsEngine,
    make_request, pitch_factor, sapi_xml, shift_wav, should_speak, trim_speech,
)


def write_wav(path: Path, rate: int = 22050, frames: int = 2205) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x01" * frames)


def wav_rate(path: Path) -> int:
    with wave.open(str(path), "rb") as w:
        return w.getframerate()


# ── 설정 ──────────────────────────────────────────
def test_settings_defaults_and_clamp():
    t = TtsSettings.from_dict({"enabled": True, "engine": "???", "volume": 500, "pitch": -99, "speed": "빠르게"})
    assert t.enabled and t.engine == "windows" and t.volume == 100 and t.pitch == -50 and t.speed == 0
    assert TtsSettings.from_dict(None) == TtsSettings()


def test_settings_roundtrip(tmp_path):
    s = Settings.load(tmp_path / "settings.json")
    s.tts.enabled, s.tts.engine, s.tts.voice, s.tts.pitch = True, "edge", "ko-KR-InJoonNeural", 10
    s.save()
    t = Settings.load(tmp_path / "settings.json").tts
    assert (t.enabled, t.engine, t.voice, t.pitch) == (True, "edge", "ko-KR-InJoonNeural", 10)


# ── 요청 ──────────────────────────────────────────
def test_trim_speech_at_word_boundary():
    long = " ".join(["웅나나!"] * 20)
    out = trim_speech(long)
    assert len(out) <= 40 and out.endswith("웅나나!")
    assert trim_speech("  웅나!   웅나나!  ") == "웅나! 웅나나!"


def test_make_request_uses_pack_style_plus_user_offset():
    t = TtsSettings(enabled=True, pitch=10, speed=-5)
    r = make_request("웅나나!", "bangboo", t)
    assert (r.text, r.engine, r.pitch, r.speed) == ("웅나나!", "windows", 45, 10)
    assert make_request("냐옹!", "cat", TtsSettings()).pitch == 45
    assert make_request("삐요!", "custom", TtsSettings()).pitch == 25
    assert make_request("", "bangboo", t) is None                 # 말소리 없는 캐릭터
    assert make_request("...!!", "bangboo", t) is None             # 문장부호뿐


def test_request_key_changes_with_settings():
    a = Request("웅나!", "windows", "", 35, 15)
    assert a.key() == Request("웅나!", "windows", "", 35, 15).key()
    assert a.key() != Request("웅나!", "windows", "", 40, 15).key()
    assert a.key() != Request("웅나!", "edge", "", 35, 15).key()


# ── Windows 엔진 (가짜 PowerShell) ────────────────
class FakePowerShell:
    def __init__(self, ok=True, stderr=b"", voices="412\tMicrosoft Heami - Korean\n409\tMicrosoft Zira - English\n"):
        self.ok, self.stderr, self.voices, self.calls = ok, stderr, voices, []

    def __call__(self, cmd, **kw):
        script = base64.b64decode(cmd[-1]).decode("utf-16-le")
        self.calls.append((script, kw))
        assert kw["stdin"] == subprocess.DEVNULL and "creationflags" in kw   # 창 없는 .exe에서도 안전하게
        if "BANGBOO_TTS_OUT" in script:
            if self.ok:
                write_wav(Path(kw["env"]["BANGBOO_TTS_OUT"]))
            return subprocess.CompletedProcess(cmd, 0 if self.ok else 1, b"", self.stderr)
        return subprocess.CompletedProcess(cmd, 0, self.voices.encode("utf-8"), b"")


def test_windows_engine_writes_wav_and_raises_pitch(tmp_path):
    ps = FakePowerShell()
    out = tmp_path / "a.wav"
    WindowsEngine(ps).synthesize(Request("웅나나! <&>", "windows", "Microsoft Heami - Korean", 35, 15), out)
    script, kw = ps.calls[0]
    assert kw["env"]["BANGBOO_TTS_VOICE"] == "Microsoft Heami - Korean"
    assert kw["env"]["BANGBOO_TTS_XML"] == '<rate absspeed="2">웅나나! &lt;&amp;&gt;</rate>'   # 특수문자 이스케이프
    assert wav_rate(out) == int(22050 * 1.35)                       # 높이 +35% → 1.35배


def test_windows_engine_errors(tmp_path):
    with pytest.raises(TtsError, match="찾지 못했어요"):
        WindowsEngine(FakePowerShell(ok=False, stderr=b"VOICE_NOT_FOUND")).synthesize(
            Request("웅나!", "windows", "없는 음성", 0, 0), tmp_path / "a.wav")
    with pytest.raises(TtsError, match="만들지 못했어요"):
        WindowsEngine(FakePowerShell(ok=False)).synthesize(Request("웅나!", "windows", "", 0, 0), tmp_path / "b.wav")


def test_windows_engine_voice_list():
    assert WindowsEngine(FakePowerShell()).voices() == [("Microsoft Heami - Korean", True), ("Microsoft Zira - English", False)]


def test_sapi_xml_and_pitch_factor():
    assert sapi_xml("웅", 100) == '<rate absspeed="10">웅</rate>'
    assert sapi_xml("웅", -200) == '<rate absspeed="-10">웅</rate>'
    assert pitch_factor(35) == 1.35 and pitch_factor(500) == 2.0 and pitch_factor(-80) == 0.7


def test_shift_wav_keeps_sound_data(tmp_path):
    path = tmp_path / "a.wav"
    write_wav(path, frames=100)
    shift_wav(path, 1.5)
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == 33075 and w.getnframes() == 100
    shift_wav(path, 1.0)                                            # 1배면 그대로
    assert wav_rate(path) == 33075


# ── Edge 엔진 (가짜 edge_tts) ─────────────────────
class FakeEdge:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []
        edge = self

        class Communicate:
            def __init__(self, text, voice, rate, pitch):
                edge.calls.append((text, voice, rate, pitch))

            async def save(self, path):
                if edge.fail:
                    raise ConnectionError("offline")
                Path(path).write_bytes(b"ID3" + b"\x00" * 200)
        self.Communicate = Communicate


def test_edge_engine(tmp_path):
    edge = FakeEdge()
    EdgeEngine(edge).synthesize(Request("냐옹!", "edge", "", 45, 0), tmp_path / "a.mp3")
    assert edge.calls == [("냐옹!", "ko-KR-SunHiNeural", "+0%", "+68Hz")]   # 음성 자동 → 선히
    with pytest.raises(TtsError, match="연결하지 못했어요"):
        EdgeEngine(FakeEdge(fail=True)).synthesize(Request("냐옹!", "edge", "", 0, 0), tmp_path / "b.mp3")
    assert not (tmp_path / "b.mp3").exists()


# ── 만들기 + 보관 ─────────────────────────────────
class CountingEngine:
    suffix = ".wav"

    def __init__(self, fail=False):
        self.n, self.fail = 0, fail

    def synthesize(self, req, out):
        self.n += 1
        if self.fail:
            raise TtsError("실패")
        write_wav(out)


def test_cache_reuses_sound(tmp_path):
    eng = CountingEngine()
    synth = Synthesizer(tmp_path, {"windows": eng})
    req = Request("웅나!", "windows", "", 35, 15)
    a = synth.synthesize(req)
    b = synth.synthesize(req)
    assert a == b and a.exists() and eng.n == 1                     # 두 번째는 보관한 것
    assert not list(tmp_path.glob("*.part*"))
    assert synth.clear() == 1 and not a.exists()


def test_edge_failure_falls_back_to_windows(tmp_path):
    logs = []
    win = CountingEngine()
    synth = Synthesizer(tmp_path, {"windows": win, "edge": CountingEngine(fail=True)}, log=logs.append)
    path = synth.synthesize(Request("웅나!", "edge", "ko-KR-SunHiNeural", 35, 15))
    assert path.suffix == ".wav" and win.n == 1 and "Windows 음성으로 대신" in logs[0]


def test_windows_failure_is_reported(tmp_path):
    synth = Synthesizer(tmp_path, {"windows": CountingEngine(fail=True)})
    with pytest.raises(TtsError):
        synth.synthesize(Request("웅나!", "windows", "", 0, 0))


def test_cache_prunes_oldest(tmp_path):
    synth = Synthesizer(tmp_path, {"windows": CountingEngine()})
    for i in range(CACHE_LIMIT + 5):
        synth.synthesize(Request(f"웅{i}", "windows", "", 0, 0))
    assert len(list(tmp_path.iterdir())) == CACHE_LIMIT


# ── 소리 낼지 ─────────────────────────────────────
def test_should_speak():
    on = TtsSettings(enabled=True)
    assert should_speak(on, fullscreen=False, dnd=False)
    assert not should_speak(TtsSettings(), fullscreen=False, dnd=False)                    # 꺼져 있음
    assert not should_speak(TtsSettings(enabled=True, volume=0), fullscreen=False, dnd=False)
    assert not should_speak(on, fullscreen=True, dnd=False)                                # 게임 중
    assert not should_speak(on, fullscreen=False, dnd=True)                                # 방해 금지
    assert should_speak(on, fullscreen=True, dnd=True, alarm=True)                         # 일정 알림은 예외
    assert should_speak(TtsSettings(enabled=True, mute_fullscreen=False, mute_dnd=False), fullscreen=True, dnd=True)


def test_not_windows_without_runner(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    with pytest.raises(TtsError, match="Windows에서만"):
        WindowsEngine().voices()


# ── Edge 음성 목록 ────────────────────────────────
EDGE_RAW = [
    {"ShortName": "ko-KR-InJoonNeural", "Locale": "ko-KR", "Gender": "Male"},
    {"ShortName": "ko-KR-SunHiNeural", "Locale": "ko-KR", "Gender": "Female"},
    {"ShortName": "ko-KR-HyunsuMultilingualNeural", "Locale": "ko-KR", "Gender": "Male"},
    {"ShortName": "en-US-AvaMultilingualNeural", "Locale": "en-US", "Gender": "Female"},
    {"ShortName": "en-US-JennyNeural", "Locale": "en-US", "Gender": "Female"},          # 한국어 못 읽음 → 제외
    {"ShortName": "fr-FR-VivienneMultilingualNeural", "Locale": "fr-FR", "Gender": "Female"},
    {"ShortName": "이상한 값", "Locale": "ko-KR"},
]


def test_edge_voice_choices_korean_first_then_multilingual():
    from logic_core.tts import edge_voice_choices
    assert edge_voice_choices(EDGE_RAW) == [
        ("ko-KR-SunHiNeural", "선히 (여성)"),                     # 기본 음성이 맨 앞
        ("ko-KR-InJoonNeural", "인준 (남성)"),
        ("ko-KR-HyunsuMultilingualNeural", "현수 (남성, 다국어)"),
        ("en-US-AvaMultilingualNeural", "Ava (여성, en-US 다국어·실험적)"),
        ("fr-FR-VivienneMultilingualNeural", "Vivienne (여성, fr-FR 다국어·실험적)"),
    ]


def test_edge_engine_lists_voices_and_uses_multilingual(tmp_path):
    edge = FakeEdge()

    async def list_voices():
        return EDGE_RAW
    edge.list_voices = list_voices
    engine = EdgeEngine(edge)
    assert len(engine.voices()) == 5
    engine.synthesize(Request("웅나!", "edge", "en-US-AvaMultilingualNeural", 0, 0), tmp_path / "a.mp3")
    engine.synthesize(Request("웅나!", "edge", "이상한 음성", 0, 0), tmp_path / "b.mp3")
    assert [c[1] for c in edge.calls] == ["en-US-AvaMultilingualNeural", "ko-KR-SunHiNeural"]   # 이상한 값은 기본으로


def test_edge_voice_list_offline():
    edge = FakeEdge()

    async def list_voices():
        raise ConnectionError("offline")
    edge.list_voices = list_voices
    with pytest.raises(TtsError, match="목록을 받지 못했어요"):
        EdgeEngine(edge).voices()


# ── 짧게 모드·미리 만들기 ─────────────────────────
def test_short_speech():
    from logic_core.tts import short_speech
    assert short_speech("웅나! 웅나나! 웅웅!!") == "웅나!!"
    assert short_speech("웅나 웅나나!") == "웅나!"
    assert short_speech("냐옹? 냐아옹?") == "냐옹?"
    assert short_speech("") == ""


def test_length_setting():
    long = "웅나! 웅나나! 웅웅!!"
    assert make_request(long, "bangboo", TtsSettings()).text == "웅나!!"              # 기본은 짧게
    assert make_request(long, "bangboo", TtsSettings(length="full")).text == long
    assert TtsSettings.from_dict({"length": "이상함"}).length == "short"


def test_warmup_covers_every_short_speech():
    """짧게 모드에서 실제로 나올 수 있는 말소리는 전부 미리 만들 목록에 있어야 한다."""
    from logic_core.speech import EMOTION_STYLE, VOICE_PACKS, custom_voice, make_speech
    from logic_core.tts import short_speech, warmup_texts
    for pack in [VOICE_PACKS["bangboo"], VOICE_PACKS["cat"], VOICE_PACKS["dog"], custom_voice("삐", "요"), custom_voice("뿅")]:
        prepared = set(warmup_texts(pack))
        assert len(prepared) <= 40
        for emotion in EMOTION_STYLE:
            for i in range(200):
                subtitle = "가" * (i % 45) + str(i) + ("?" if i % 5 == 0 else "")
                assert short_speech(make_speech(subtitle, emotion, pack)) in prepared
    assert warmup_texts(VOICE_PACKS["none"]) == []


def test_warm_makes_missing_and_stops_on_repeated_failure(tmp_path):
    eng = CountingEngine()
    synth = Synthesizer(tmp_path, {"windows": eng})
    reqs = [Request(f"웅{i}!", "windows", "", 0, 0) for i in range(5)]
    synth.synthesize(reqs[0])
    assert synth.warm(reqs) == 4 and eng.n == 5                     # 이미 있는 건 건너뜀
    assert synth.warm(reqs) == 0
    bad = CountingEngine(fail=True)
    logs = []
    assert Synthesizer(tmp_path / "b", {"windows": bad}, log=logs.append).warm(reqs) == 0
    assert bad.n == 3 and "멈춤" in logs[0]                          # 3번 연달아 실패하면 멈춤
    assert Synthesizer(tmp_path / "c", {"windows": CountingEngine()}).warm(reqs, cancelled=lambda: True) == 0


def test_edge_no_audio_message(tmp_path):
    class ConnectionClosedBeforeAudio(Exception):
        pass
    edge = FakeEdge()

    class Communicate:
        def __init__(self, *a, **k):
            pass

        async def save(self, path):
            raise ConnectionClosedBeforeAudio()
    edge.Communicate = Communicate
    with pytest.raises(TtsError, match="읽지 못했어요"):
        EdgeEngine(edge).synthesize(Request("웅나!", "edge", "en-US-AvaMultilingualNeural", 0, 0), tmp_path / "a.mp3")


def test_windows_non_korean_voice_hint(tmp_path):
    with pytest.raises(TtsError, match="한국어가 아닌 음성"):
        WindowsEngine(FakePowerShell(ok=False)).synthesize(Request("웅나!", "windows", "Microsoft Zira", 0, 0), tmp_path / "a.wav")
