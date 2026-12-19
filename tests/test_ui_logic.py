"""상주 앱의 Qt 없는 로직 테스트 (PySide6 없이도 돌아감)."""

from pathlib import Path

from desktop.ui_logic import (
    ASSET_DIR, UiPrefs, bubble_duration_ms, bubble_html, default_position, find_character_image, notice_html, valid_position,
)
from logic_core.speech import EMOTION_STYLE


def test_every_emotion_has_a_character_image():
    # speech.py에 있는 모든 감정에 그림이 있어야 함
    for emotion in EMOTION_STYLE:
        path = find_character_image(emotion, ASSET_DIR)   # 기본 그림만 (사용자 그림과 상관없이)
        assert path is not None and path.stem == emotion


def test_png_is_preferred_over_svg(tmp_path):
    (tmp_path / "happy.svg").write_text("<svg/>")
    (tmp_path / "happy.png").write_bytes(b"png")
    assert find_character_image("happy", tmp_path).suffix == ".png"


def test_unknown_emotion_falls_back_to_neutral(tmp_path):
    (tmp_path / "neutral.svg").write_text("<svg/>")
    assert find_character_image("furious", tmp_path).name == "neutral.svg"
    assert find_character_image("furious", Path(tmp_path / "empty")) is None


def test_bubble_duration_grows_with_text_and_is_clamped():
    assert bubble_duration_ms("짧") == 4000
    assert bubble_duration_ms("가" * 30) > bubble_duration_ms("가" * 10)
    assert bubble_duration_ms("가" * 1000) == 15000


def test_bubble_html_escapes_text():
    html = bubble_html("웅나!", "<script>x</script>\n둘째 줄")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<br>둘째 줄" in html
    assert "&lt;b&gt;" in notice_html("<b>")


def test_prefs_roundtrip_and_broken_file(tmp_path):
    path = tmp_path / "ui.json"
    UiPrefs(x=10, y=20).save(path)
    assert UiPrefs.load(path) == UiPrefs(x=10, y=20)
    path.write_bytes("{깨진 파일".encode("cp949"))
    assert UiPrefs.load(path) == UiPrefs()
    assert UiPrefs.load(tmp_path / "none.json") == UiPrefs()


SCREEN = (0, 0, 1920, 1040)
SIZE = (280, 380)


def test_valid_position_on_screen():
    assert valid_position(100, 100, SIZE, [SCREEN])


def test_position_off_screen_is_rejected():
    # 예전에 쓰던 오른쪽 보조 모니터 위치 (지금은 연결 안 됨)
    assert not valid_position(2500, 300, SIZE, [SCREEN])
    assert not valid_position(None, None, SIZE, [SCREEN])


def test_position_on_second_monitor_is_kept():
    second = (1920, 0, 1920, 1080)
    assert valid_position(2500, 300, SIZE, [SCREEN, second])


def test_mostly_off_screen_is_rejected():
    assert not valid_position(1800, 100, SIZE, [SCREEN])   # 창 대부분이 화면 밖


def test_default_position_is_bottom_right():
    assert default_position(SIZE, SCREEN) == (1920 - 280 - 16, 1040 - 380 - 16)


def test_notice_keeps_line_breaks():
    assert "첫 줄<br>둘째 줄" in notice_html("첫 줄\n둘째 줄")


def test_long_results_go_to_dialog():
    from desktop.ui_logic import needs_dialog
    assert not needs_dialog("에너지를 100%로 맞췄어요.")
    assert needs_dialog("\n".join(["- 줄"] * 8))
    assert needs_dialog("가" * 200)


# ── "설정창 켜줘" ─────────────────────────────────────────
import pytest

from desktop.ui_logic import wants_settings


@pytest.mark.parametrize("text", [
    "옵션창 켜줘", "설정창 켜줘.", "/option", "/options", "/settings", "/설정", "/OPTION",
    "설정 열어줘", "설정 좀 열어 줘", "환경설정 좀 보여줘", "옵션 창 띄워줘", "설정 화면 보여줄래?",
    "세팅창 열어", "설정을 열어줘", "방부야 설정창 좀 켜줄래?", "open settings", "Open the options",
])
def test_wants_settings(text):
    assert wants_settings(text)


@pytest.mark.parametrize("text", [
    "알람 설정해줘", "오늘 날씨 어때?", "설정이 뭐야?", "메모장 켜줘", "옵션이 몇 개야?",
    "설정 바꿨어", "기본 설정값이 궁금해", "", "/state",
])
def test_not_settings(text):
    assert not wants_settings(text)


# ── 목소리(TTS) 탭·켜고 끄기 ─────────────────────────
def test_voice_tab_intents():
    from desktop.ui_logic import TAB_CHARACTER, TAB_VOICE, settings_target
    for text in ("음성 설정 열어줘", "소리 크기 바꿔줘", "목소리 크기 줄여줘", "볼륨 키워줘", "/voice", "/tts"):
        assert settings_target(text) == TAB_VOICE, text
    assert settings_target("목소리 바꿔줘") == TAB_CHARACTER          # 말소리(웅나·냐옹) 바꾸기는 캐릭터 탭


def test_voice_toggle():
    from desktop.ui_logic import voice_toggle
    assert voice_toggle("목소리 켜줘") is True
    assert voice_toggle("소리 꺼줘") is False
    assert voice_toggle("음성 좀 꺼줘") is False
    assert voice_toggle("TTS 켜") is True
    assert voice_toggle("목소리 바꿔줘") is None
    assert voice_toggle("유튜브 소리 꺼줘") is None                    # 문장 맨 앞이 아니면 다른 얘기


def test_listen_tab_intents():
    from desktop.ui_logic import TAB_LISTEN, TAB_VOICE, settings_target
    for text in ("호출어 바꿔줘", "음성 명령 설정 열어줘", "마이크 설정 열어줘", "/mic"):
        assert settings_target(text) == TAB_LISTEN, text
    assert settings_target("음성 설정 열어줘") == TAB_VOICE            # 목소리(TTS)는 그대로


def test_mcp_tab_intents():
    from desktop.ui_logic import TAB_MCP, settings_target
    for text in ("/mcp", "MCP 설정 열어줘", "mcp 설정 켜줘"):
        assert settings_target(text) == TAB_MCP, text


def test_compose_height_grows_between_min_and_max():
    from desktop.ui_logic import compose_height, COMPOSE_MIN_LINES, COMPOSE_MAX_LINES
    assert compose_height(1, 20, 10) == COMPOSE_MIN_LINES * 20 + 10
    assert compose_height(5, 20, 10) == 5 * 20 + 10
    assert compose_height(50, 20, 10) == COMPOSE_MAX_LINES * 20 + 10


def test_compose_history_key_only_at_edges():
    from desktop.ui_logic import compose_history_key
    assert compose_history_key("", 0, up=True) and compose_history_key("", 0, up=False)
    assert compose_history_key("한 줄", 2, up=True) and compose_history_key("한 줄", 2, up=False)
    text = "첫 줄\n둘째 줄\n셋째 줄"
    assert compose_history_key(text, 1, up=True)           # 첫 줄에서 ↑ → 기록
    assert not compose_history_key(text, 1, up=False)      # 첫 줄에서 ↓ → 다음 줄로
    assert not compose_history_key(text, 6, up=True)       # 가운데 줄에서 ↑ → 윗줄로
    assert compose_history_key(text, len(text), up=False)  # 마지막 줄에서 ↓ → 기록
    assert compose_history_key(text, 999, up=False)


def test_compose_outgoing_trims_and_keeps_line_breaks():
    from desktop.ui_logic import compose_outgoing
    assert compose_outgoing("  \n안녕   \n\n\n\n\n방부야 \n ") == "안녕\n\n방부야"
    assert compose_outgoing("a\r\nb c d") == "a\nb\nc\nd"
    assert compose_outgoing("   \n  ") == ""
    assert compose_outgoing("/help") == "/help"


def test_attach_label_and_placeholder():
    from desktop.ui_logic import attach_label, attach_placeholder
    assert attach_label([]) == ""
    assert attach_label(["회의록.pdf"]) == "📎 회의록.pdf"
    assert attach_label(["a.txt", "b.png", "c.md"]) == "📎 a.txt 외 2개"
    long = "아주아주긴파일이름" * 5 + ".pdf"
    assert attach_label([long]).endswith("…") and len(attach_label([long])) == 2 + 24
    assert attach_placeholder([], "기본") == "기본"
    assert "빈 Enter: 요약" in attach_placeholder(["a.txt"], "기본")
    short = attach_placeholder(["a.txt"], "기본", short=True)
    assert short == "📎 a.txt · 할 일 (빈 Enter: 요약)" and len(short) < 30


def test_outgoing_text_allows_empty_only_with_attachments():
    from desktop.ui_logic import outgoing_text
    assert outgoing_text("  요약해줘 ", False) == "요약해줘"
    assert outgoing_text("   ", True) == ""
    assert outgoing_text("   ", False) is None


def test_qt_escape_keeps_quotes():
    from desktop.ui_logic import qt_escape
    assert qt_escape("'실행 파일 고르기'로 \"a\" <b> & c") == "'실행 파일 고르기'로 \"a\" &lt;b&gt; &amp; c"


def test_approval_rows_shorten_paths():
    from desktop.ui_logic import approval_rows
    root, rows = approval_rows([
        "MCP 서버 'filesystem'의 'create_directory' 도구를 쓸게요 — path: C:\\Users\\U\\Downloads\\문서",
        "MCP 서버 'filesystem'의 'move_file' 도구를 쓸게요 — source: C:\\Users\\U\\Downloads\\a.pdf, "
        "destination: C:\\Users\\U\\Downloads\\문서\\a.pdf",
        "메모를 지울게요",
    ])
    assert root == "C:\\Users\\U\\Downloads"
    assert rows == [("폴더 만들기", "문서"), ("옮기기", "a.pdf  →  문서\\a.pdf"), ("", "메모를 지울게요")]


def test_approval_rows_without_common_folder():
    from desktop.ui_logic import approval_rows
    root, rows = approval_rows(["MCP 서버 's'의 'move_file' 도구를 쓸게요 — source: C:\\a.txt, destination: D:\\b.txt",
                                "MCP 서버 's'의 'other' 도구를 쓸게요 — x: 1"])
    assert root == "" and rows == [("옮기기", "C:\\a.txt  →  D:\\b.txt"), ("other", "x: 1")]
