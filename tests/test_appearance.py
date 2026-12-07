"""외형(사용자 그림) 관리 테스트."""

import pytest

from desktop.appearance import EMOTIONS, AppearanceError, AppearanceStore, check_image_file
from desktop.ui_logic import TAB_API, TAB_APPEARANCE, TAB_CHARACTER, bubble_html, find_character_image, settings_target


def make_file(folder, name, data=b"GIF89a"):
    path = folder / name
    path.write_bytes(data)
    return path


def test_set_image_copies_file(tmp_path):
    src = make_file(tmp_path, "my_cat.gif")
    store = AppearanceStore(tmp_path / "custom")
    target = store.set_image("happy", src)
    assert target == tmp_path / "custom" / "happy.gif"
    assert target.read_bytes() == b"GIF89a"
    src.unlink()                      # 원본을 지워도
    assert store.custom_image("happy") == target   # 복사본은 남음


def test_changing_format_removes_old_file(tmp_path):
    store = AppearanceStore(tmp_path / "custom")
    store.set_image("happy", make_file(tmp_path, "a.gif"))
    store.set_image("happy", make_file(tmp_path, "b.png", b"png"))
    files = sorted(p.name for p in (tmp_path / "custom").iterdir())
    assert files == ["happy.png"]


def test_setting_same_file_again_is_safe(tmp_path):
    store = AppearanceStore(tmp_path / "custom")
    target = store.set_image("sad", make_file(tmp_path, "s.png", b"png"))
    store.set_image("sad", target)    # 이미 복사된 파일을 다시 골라도 지워지지 않음
    assert target.read_bytes() == b"png"


def test_reset_and_reset_all(tmp_path):
    store = AppearanceStore(tmp_path / "custom")
    for emotion in ("happy", "sad"):
        store.set_image(emotion, make_file(tmp_path, f"{emotion}.png", b"png"))
    store.reset("happy")
    assert store.custom_image("happy") is None and store.custom_image("sad") is not None
    store.reset_all()
    assert all(store.custom_image(e) is None for e in EMOTIONS)


def test_rejects_bad_files(tmp_path):
    store = AppearanceStore(tmp_path / "custom")
    with pytest.raises(AppearanceError):
        store.set_image("happy", make_file(tmp_path, "note.txt"))
    with pytest.raises(AppearanceError):
        store.set_image("happy", tmp_path / "없는파일.png")
    with pytest.raises(AppearanceError):
        store.set_image("furious", make_file(tmp_path, "x.png"))


def test_rejects_huge_file(tmp_path, monkeypatch):
    import desktop.appearance as appearance
    monkeypatch.setattr(appearance, "MAX_IMAGE_BYTES", 10)
    with pytest.raises(AppearanceError, match="너무 커요"):
        check_image_file(make_file(tmp_path, "big.gif", b"x" * 11))


# ── 어떤 그림을 보여 줄지 ─────────────────────────────────
def test_custom_image_wins_and_neutral_covers_other_emotions(tmp_path):
    custom, default = tmp_path / "custom", tmp_path / "default"
    custom.mkdir()
    default.mkdir()
    for e in ("neutral", "happy", "sad"):
        make_file(default, f"{e}.svg", b"<svg/>")
    folders = (custom, default)

    assert find_character_image("happy", folders).parent == default      # 사용자 그림 없음 → 기본
    make_file(custom, "neutral.gif")
    # 사용자 '보통'만 있어도 모든 표정에 사용자 그림 (기본 캐릭터와 섞이지 않게)
    assert find_character_image("happy", folders) == custom / "neutral.gif"
    make_file(custom, "happy.png", b"png")
    assert find_character_image("happy", folders) == custom / "happy.png"
    assert find_character_image("sad", folders) == custom / "neutral.gif"


def test_gif_is_preferred_in_same_folder(tmp_path):
    make_file(tmp_path, "happy.png", b"png")
    make_file(tmp_path, "happy.gif")
    assert find_character_image("happy", tmp_path).suffix == ".gif"


def test_bubble_without_speech_shows_only_subtitle():
    assert bubble_html("", "안녕하세요") == "안녕하세요"
    assert "<b>냐옹!</b>" in bubble_html("냐옹!", "안녕하세요")


# ── 말로 특정 탭 열기 ─────────────────────────────────────
@pytest.mark.parametrize("text, tab", [
    ("옵션창 켜줘", ""), ("/option", ""),
    ("말투 고양이로 바꿔줘", TAB_CHARACTER), ("목소리 바꾸고 싶어", TAB_CHARACTER), ("성격 좀 바꿔줄래?", TAB_CHARACTER),
    ("외형 바꿔줘", TAB_APPEARANCE), ("스킨 변경할래", TAB_APPEARANCE), ("캐릭터 그림 바꿔줘", TAB_APPEARANCE),
    ("API 키 변경할래", TAB_API), ("api key 등록", TAB_API),
])
def test_settings_target(text, tab):
    assert settings_target(text) == tab


@pytest.mark.parametrize("text", [
    "알람 설정해줘", "내 이름은 민준이야", "캐릭터가 귀여워서 기분이 바뀌었어", "말투가 마음에 들어", "키 바꿨어",
])
def test_settings_target_ignores(text):
    assert settings_target(text) is None


# ── 내보내기 ──
def test_export_image_uses_applied_picture_and_source_extension(tmp_path):
    src = tmp_path / "me.gif"
    src.write_bytes(b"GIF89a-fake")
    store = AppearanceStore(tmp_path / "custom")
    store.set_image("happy", src)
    saved = store.export_image("happy", tmp_path / "out" / "bangboo_happy.png")   # 확장자를 잘못 골라도
    assert saved.name == "bangboo_happy.gif" and saved.read_bytes() == b"GIF89a-fake"


def test_export_default_picture_when_no_custom(tmp_path):
    store = AppearanceStore(tmp_path / "custom")
    path = store.applied_image("neutral")
    if path is None:      # 기본 그림이 없는 환경이면 오류로 알려 줌
        with pytest.raises(AppearanceError):
            store.export_image("neutral", tmp_path / "x.png")
    else:
        assert store.export_image("neutral", tmp_path / f"x{path.suffix}").read_bytes() == path.read_bytes()


def test_export_all_zip_has_every_emotion(tmp_path):
    import zipfile
    src = tmp_path / "me.png"
    src.write_bytes(b"\x89PNG-fake")
    store = AppearanceStore(tmp_path / "custom")
    store.set_image("neutral", src)          # '보통'만 바꿔도 모든 표정이 이 그림
    names = store.export_all(tmp_path / "all")  # .zip 없이 줘도 붙여 줌
    assert sorted(names) == sorted(f"{e}.png" for e in EMOTIONS)
    with zipfile.ZipFile(tmp_path / "all.zip") as zf:
        assert zf.read("sad.png") == b"\x89PNG-fake"
