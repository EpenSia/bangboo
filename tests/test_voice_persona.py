"""말소리 팩, 캐릭터 설정(이름·성격·말소리), 설정 저장 테스트."""

import json
from datetime import datetime

import pytest

from logic_core.core import LLMResponse, LogicCore
from logic_core.persona import PRESETS, CharacterProfile, build_persona, make_example, with_subject_josa
from logic_core.settings import Settings
from logic_core.speech import VOICE_PACKS, custom_voice, make_speech

NOW = datetime(2026, 11, 30, 9, 0)


# ── 말소리 ────────────────────────────────────────────────
@pytest.mark.parametrize("pack_id, allowed", [
    ("bangboo", set("웅나")),
    ("cat", set("냐아옹냥미야")),
    ("dog", set("멍왈끼잉")),
])
def test_each_pack_uses_only_its_sounds(pack_id, allowed):
    pack = VOICE_PACKS[pack_id]
    for emotion in ["neutral", "happy", "excited", "sad", "angry", "confused", "sleepy"]:
        for text in ["안녕!", "오늘 일정이 세 개 남았어요!", "방금 뭐라고 했어요?", "가" * 40]:
            speech = make_speech(text, emotion, pack)
            letters = {c for c in speech if c not in " !.?~"}
            assert letters and letters <= allowed, (pack_id, speech)


def test_none_pack_is_silent():
    assert make_speech("안녕!", "happy", VOICE_PACKS["none"]) == ""


def test_speech_is_deterministic_and_voice_specific():
    cat = VOICE_PACKS["cat"]
    assert make_speech("안녕!", "happy", cat) == make_speech("안녕!", "happy", cat)
    assert make_speech("안녕!", "happy", cat) != make_speech("안녕!", "happy", VOICE_PACKS["bangboo"])


def test_default_pack_is_bangboo():
    assert set(make_speech("안녕하세요!", "happy")) <= set("웅나 !")


def test_question_ends_with_question_mark():
    assert make_speech("뭐라고요?", "happy", VOICE_PACKS["cat"]).endswith("?")


def test_custom_voice():
    pack = custom_voice("삐", "요")
    speech = make_speech("오늘 일정이 세 개 남았어요!", "excited", pack)
    assert speech.startswith("삐") and set(speech) <= set("삐요 !")
    assert make_speech("안녕", "happy", custom_voice("뿅")).startswith("뿅")   # 늘임 없이도 됨


@pytest.mark.parametrize("args", [("",), ("  ",), ("너무길다", "요"), ("삐", "너무길다")])
def test_custom_voice_rejects_bad_input(args):
    with pytest.raises(ValueError):
        custom_voice(*args)


# ── 캐릭터 설정 ───────────────────────────────────────────
def test_presets_are_valid():
    for name, profile in PRESETS.items():
        profile.validate()
    assert PRESETS["고양이 집사"].voice == "cat"
    assert PRESETS["사람 비서"].voice_pack().silent


def test_profile_roundtrip_and_defaults():
    p = CharacterProfile(name="냥집사", voice="custom", custom={"start": "냥", "stretch": "", "end": ""})
    assert CharacterProfile.from_dict(p.to_dict()) == p
    assert CharacterProfile.from_dict(None) == CharacterProfile()
    assert CharacterProfile.from_dict({"name": ""}).name == "방부"


def test_broken_custom_voice_falls_back_to_bangboo():
    p = CharacterProfile(voice="custom", custom={"start": "", "stretch": "", "end": ""})
    assert p.voice_pack().id == "bangboo"
    assert CharacterProfile(voice="dragon").voice_pack().id == "bangboo"


@pytest.mark.parametrize("profile", [
    CharacterProfile(name=""),
    CharacterProfile(name="가" * 13),
    CharacterProfile(description=""),
    CharacterProfile(voice="dragon"),
    CharacterProfile(voice="custom", custom={"start": "", "stretch": "", "end": ""}),
])
def test_validate_rejects(profile):
    with pytest.raises(ValueError):
        profile.validate()


def test_persona_mentions_name_and_voice_rule():
    cat = build_persona(PRESETS["고양이 집사"])
    assert "냥집사" in cat and "subtitle에는 그 소리를 쓰지 말고" in cat
    human = build_persona(PRESETS["사람 비서"])
    assert "말소리 없이" in human


def test_make_example():
    assert make_example(VOICE_PACKS["bangboo"]) == "웅나"
    assert make_example(VOICE_PACKS["cat"]) == "냐옹"
    assert make_example(VOICE_PACKS["none"]) == ""


@pytest.mark.parametrize("name, expected", [("방부", "방부가"), ("냥집사", "냥집사가"), ("레온", "레온이"),
                                            ("비서", "비서가"), ("Bob", "Bob가"), ("", "")])
def test_subject_josa(name, expected):
    assert with_subject_josa(name) == expected


# ── 로직코어에 적용 ───────────────────────────────────────
class OneAnswer:
    def __init__(self):
        self.system = None

    def chat(self, system, messages, tools, allow_tools=True):
        self.system = system
        return LLMResponse(json.dumps({"subtitle": "안녕하세요!", "emotion": "happy",
                                       "user_event": "chat", "remember": []}, ensure_ascii=False))


def test_core_uses_profile_voice_and_persona(tmp_path):
    llm = OneAnswer()
    core = LogicCore(llm, data_dir=tmp_path, profile=PRESETS["고양이 집사"], now=NOW)
    reply = core.talk("안녕", now=NOW)
    assert set(reply.speech) <= set("냐아옹냥미 !")
    assert "냥집사" in llm.system


def test_core_human_mode_has_no_speech(tmp_path):
    core = LogicCore(OneAnswer(), data_dir=tmp_path, profile=PRESETS["사람 비서"], now=NOW)
    assert core.talk("안녕", now=NOW).speech == ""


def test_profile_can_change_at_runtime(tmp_path):
    core = LogicCore(OneAnswer(), data_dir=tmp_path, now=NOW)
    assert "웅" in core.talk("안녕", now=NOW).speech
    core.profile = PRESETS["강아지 집사"]
    assert set(core.talk("안녕", now=NOW).speech) <= set("멍왈끼잉 !")


# ── 설정 저장 ─────────────────────────────────────────────
def test_settings_save_keeps_other_keys(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"apps": {"메모장": {"path": "notepad.exe"}}, "my_note": "직접 넣은 값"},
                               ensure_ascii=False), encoding="utf-8")
    s = Settings.load(path)
    s.character = PRESETS["고양이 집사"]
    s.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["my_note"] == "직접 넣은 값"
    assert data["apps"]["메모장"]["path"] == "notepad.exe"
    assert Settings.load(path).character.name == "냥집사"


def test_settings_save_refuses_to_overwrite_broken_file(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings.load(path)
    path.write_text("{깨진 json", encoding="utf-8")
    with pytest.raises(ValueError):
        s.save()
    assert path.read_text(encoding="utf-8") == "{깨진 json"


def test_settings_save_refuses_non_utf8_file(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings.load(path)
    path.write_bytes('{"메모": "ANSI로 저장"}'.encode("cp949"))      # 메모장에서 ANSI로 저장한 경우
    with pytest.raises(ValueError):
        s.save()
    assert path.read_bytes() == '{"메모": "ANSI로 저장"}'.encode("cp949")


def test_settings_without_character_uses_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"apps": {}}', encoding="utf-8")
    assert Settings.load(path).character == CharacterProfile()
