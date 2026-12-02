"""음성 명령 테스트: 호출어 알아듣기, 이름만 불렀을 때, 잡음 거르기, 소리 감지, 형식 변환, Whisper(가짜), 설정."""

import math
import random
from array import array
from types import SimpleNamespace

import pytest

from logic_core.listen import (
    Heard, ListenError, ListenSettings, SpeechDetector, WakeController, WhisperTranscriber,
    clean_wake_words, looks_like_noise, prompt_hint, similarity, split_wake, to_mono16k, wake_word_problem,
)
from logic_core.settings import Settings

W = ["방부"]


# ── 호출어 ──────────────────────────────────────────
@pytest.mark.parametrize("text, command", [
    ("방부야, 오늘 날씨 알려줘.", "오늘 날씨 알려줘"),
    ("방부야 30분 뒤에 알려줘", "30분 뒤에 알려줘"),
    ("방보야 날씨", "날씨"),                     # Whisper가 조금 다르게 적어도
    ("바부야 날씨", "날씨"),
    ("방 부야 메모장 켜줘", "메모장 켜줘"),       # 띄어 써도
    ("어, 방부야 메모장 켜줘", "메모장 켜줘"),    # 앞에 '어', '헤이'가 붙어도
    ("헤이 방부 노래 틀어줘", "노래 틀어줘"),
    ("방부님 안녕", "안녕"),
    ("방부야.", ""),                             # 이름만
])
def test_split_wake_matches(text, command):
    assert split_wake(text, W) == (True, command)


@pytest.mark.parametrize("text", [
    "밥 먹자", "방금 뭐라고 했어", "바보야", "부방아 날씨", "오늘 방부가 귀여웠어", "", "...",
])
def test_split_wake_ignores(text):
    assert split_wake(text, W) == (False, "")


def test_similarity():
    assert similarity("방부", "방부") == 1
    assert similarity("방부", "방보") >= 0.75
    assert similarity("방부", "방금") < 0.75 and similarity("방부", "바보") < 0.75


def test_custom_wake_words():
    words = clean_wake_words(["방부 집사", "냥이야", "x", "냥이"])
    assert words == ["방부집사", "냥이"]                                  # 공백·'야' 정리, 1글자·중복 제외
    assert split_wake("방부 집사야 날씨 알려줘", words) == (True, "날씨 알려줘")
    assert split_wake("냥이야 메모장", words) == (True, "메모장")
    assert wake_word_problem("밥") and wake_word_problem("방부") is None


# ── 이름만 불렀을 때·잡음 ─────────────────────────────
def test_wake_then_follow_up_command():
    c = WakeController(lambda: W, lambda: 8)
    assert c.handle("방부야", 0) == Heard("wake")
    assert c.armed
    assert c.handle("시청해 주셔서 감사합니다.", 1) is None              # Whisper가 지어낸 잡음은 무시하고 계속 기다림
    assert c.armed
    assert c.handle("날씨 알려줘", 2) == Heard("command", "날씨 알려줘")
    assert not c.armed
    assert c.handle("날씨 알려줘", 3) is None                            # 다시 이름을 불러야 함


def test_follow_up_expires():
    c = WakeController(lambda: W, lambda: 8)
    c.handle("방부야", 0)
    assert c.handle("날씨 알려줘", 9) is None and not c.armed


def test_direct_command_and_unrelated_talk():
    c = WakeController(lambda: W, lambda: 8)
    assert c.handle("방부야 메모장 켜줘", 0) == Heard("command", "메모장 켜줘")
    assert c.handle("오늘 점심 뭐 먹지", 1) is None                      # 이름 없이 한 말(통화·회의)은 무시
    assert c.handle("   ", 2) is None


def test_looks_like_noise():
    for t in ("시청해주셔서 감사합니다", "구독과 좋아요 부탁드려요", "MBC 뉴스 김철수입니다", "감사합니다.", "음.", "..."):
        assert looks_like_noise(t), t
    assert not looks_like_noise("날씨 알려줘")
    assert not looks_like_noise("회의 끝나고 감사합니다 메일 써줘")


def test_prompt_hint():
    assert prompt_hint(["방부"]) == "방부야, 오늘 날씨 알려줘."


# ── 소리 감지 ─────────────────────────────────────────
def tone(sec, amp, freq=220):
    n = int(16000 * sec)
    return array("h", [int(amp * math.sin(2 * math.pi * freq * i / 16000) * (0.6 + 0.4 * math.sin(2 * math.pi * 4 * i / 16000)))
                       for i in range(n)]).tobytes()


def noise(sec, amp, seed=1):
    rng = random.Random(seed)
    return array("h", [int(rng.uniform(-amp, amp)) for _ in range(int(16000 * sec))]).tobytes()


def detect(audio, sensitivity=50):
    d = SpeechDetector(sensitivity)
    out = []
    for i in range(0, len(audio), 3200):                  # 0.1초씩 (마이크처럼 조금씩)
        out += d.feed(audio[i:i + 3200])
    return [len(o) / 32000 for o in out]


def test_detects_speech_and_skips_blips():
    got = detect(noise(2, 150) + tone(1.2, 5000) + noise(1.5, 150) + tone(0.1, 5000) + noise(1.5, 150) + tone(2, 4000) + noise(1, 150))
    assert len(got) == 2                                   # 0.1초 '탁' 소리는 버림
    assert 1.2 <= got[0] <= 2.5 and 2.0 <= got[1] <= 3.3    # 앞 0.3초·뒤 0.75초 여유 포함


def test_steady_fan_noise_is_not_speech():
    assert detect(noise(20, 1500)) == []


def test_speech_over_fan_noise():
    assert len(detect(noise(3, 1500) + tone(1.5, 8000) + noise(2, 1500))) == 1


def test_long_speech_is_cut():
    got = detect(noise(1.5, 100) + tone(20, 5000) + noise(1, 100))
    assert got and max(got) <= 15.1


def test_sensitivity_changes_threshold():
    quiet_voice = noise(2, 100) + tone(1, 450) + noise(1.5, 100)
    assert detect(quiet_voice, sensitivity=100) and not detect(quiet_voice, sensitivity=0)


def test_quiet_microphone_is_heard_at_default_sensitivity():
    """입력이 작은 마이크(말소리 크기 300 안팎)도 기본 민감도에서 알아들어야 함."""
    assert len(detect(noise(2, 60) + tone(1.2, 500) + noise(1.5, 60))) == 1


def test_level_meter_half_means_threshold():
    d = SpeechDetector(50)
    d.feed(noise(1.2, 100))
    assert d.level < 0.5                                     # 조용함 → 절반 아래
    d.feed(tone(0.2, 6000))
    assert d.level > 0.5                                     # 말소리 → 절반 넘음


# ── 소리 형식 변환 ────────────────────────────────────
def test_to_mono16k_passthrough_and_convert():
    np = pytest.importorskip("numpy")
    pcm = tone(0.1, 1000)
    assert to_mono16k(pcm, 16000, 1, "int16") is pcm
    stereo48 = np.repeat(np.frombuffer(tone(0.3, 1000, 440), dtype=np.int16), 3)        # 48kHz처럼 늘림
    stereo48 = np.stack([stereo48, stereo48], axis=1).astype(np.float32) / 32768
    out = to_mono16k(stereo48.tobytes(), 48000, 2, "float")
    assert abs(len(out) / 2 - 4800) <= 2                    # 0.3초 × 16000


# ── Whisper (가짜 모델) ───────────────────────────────
class FakeModel:
    def __init__(self, segments):
        self.segments, self.calls = segments, []

    def transcribe(self, audio, **kw):
        self.calls.append(kw)
        return iter(self.segments), None


def seg(text, no_speech=0.1, logprob=-0.3):
    return SimpleNamespace(text=text, no_speech_prob=no_speech, avg_logprob=logprob)


def test_whisper_transcriber_with_fake_model(tmp_path):
    pytest.importorskip("numpy")
    model = FakeModel([
        seg(" 방부야,"), seg(" 날씨 알려줘."),
        seg(" 시청해 주셔서", no_speech=0.9, logprob=-1.5),     # 말이 아닐 확률 높고 자신도 없음 → 버림
        seg(" 웅얼", no_speech=0.2, logprob=-2),                # 자신은 없지만 말소리는 맞음 → 남김 (Whisper 규칙과 같게)
    ])
    loads = []
    t = WhisperTranscriber("small", tmp_path, loader=lambda name, folder: loads.append(name) or model)
    assert not t.ready
    assert t.transcribe(tone(0.5, 3000), hint="방부야, 오늘 날씨 알려줘.") == "방부야, 날씨 알려줘. 웅얼"
    t.transcribe(tone(0.5, 3000))
    assert loads == ["small"] and t.ready                   # 모델은 한 번만 준비
    kw = model.calls[0]
    assert kw["language"] == "ko" and kw["initial_prompt"] == "방부야, 오늘 날씨 알려줘."


def test_whisper_missing_package(monkeypatch, tmp_path):
    import builtins
    real = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "faster_whisper":
            raise ImportError("no")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ListenError, match="faster-whisper"):
        WhisperTranscriber("small", tmp_path).load()


# ── 설정 ──────────────────────────────────────────────
def test_settings_roundtrip_and_defaults(tmp_path):
    s = Settings.load(tmp_path / "settings.json")
    assert not s.listen.enabled and s.listen.model == "small"
    assert s.listen.effective_wake_words("방부") == ["방부"]
    s.listen.enabled, s.listen.wake_words, s.listen.sensitivity = True, ["방부", "집사"], 70
    s.save()
    li = Settings.load(tmp_path / "settings.json").listen
    assert (li.enabled, li.wake_words, li.sensitivity) == (True, ["방부", "집사"], 70)


def test_settings_cleanup():
    li = ListenSettings.from_dict({"wake_words": "방부야, 밥", "model": "huge", "sensitivity": 500, "follow_up": 1})
    assert li.wake_words == ["방부"] and li.model == "small" and li.sensitivity == 100 and li.follow_up == 3
    assert ListenSettings().effective_wake_words("냥") == ["방부"]            # 캐릭터 이름이 1글자면 기본값
