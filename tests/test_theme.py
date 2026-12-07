"""화면 테마 (레트로 / 클래식): 스타일시트 글, 말풍선 HTML, 설정 저장."""

import re

import pytest

from desktop import theme
from desktop.ui_logic import bubble_html, notice_html
from logic_core.chatlog import ChatLog, LogEntry
from logic_core.settings import GeneralSettings


@pytest.fixture(autouse=True)
def restore_theme():
    yield
    theme.set_current("classic")


def test_default_setting_is_retro_and_unknown_falls_back():
    assert GeneralSettings.from_dict({}).theme == "retro"
    assert GeneralSettings.from_dict({"theme": "classic"}).theme == "classic"
    assert GeneralSettings.from_dict({"theme": "neon"}).theme == "retro"
    assert theme.set_current("neon").id == theme.DEFAULT_THEME


def test_classic_bubble_unchanged():
    theme.set_current("classic")
    assert bubble_html("웅나!", "안녕") == "<b>웅나!</b><br><span style='color:#5b6b6a'>안녕</span>"
    assert notice_html("알림") == "<span style='color:#2F5E5A'>🔔 알림</span>"
    assert theme.app_qss(theme.CLASSIC) == "" and theme.palette_colors(theme.CLASSIC) == {}


def test_retro_bubble_is_tape_label_and_escaped():
    theme.set_current("retro")
    html = bubble_html("웅나!", "<b>x</b>")
    assert theme.RETRO.speech_tag in html and "웅나!" in html and "&lt;b&gt;x" in html and "<b>x" not in html
    note = notice_html("알림")
    assert "color:#FF5500" in note and "▲" in note and "알림" in note
    assert bubble_html("", "뜻만") == "뜻만"


def test_retro_qss_is_balanced_and_covers_widgets():
    qss = theme.app_qss(theme.RETRO)
    assert qss.count("{") == qss.count("}")
    for sel in ("QMenu", "QTabBar::tab:selected", "QPushButton:hover", "QPushButton:pressed", "QHeaderView::section",
                "QGroupBox::title", "QCheckBox::indicator:checked", "#PlayHeader", "#ChatLogWindow", "#HazardStrip"):
        assert sel in qss
    assert "QWidget {" not in qss and "\nQLabel {" not in qss    # 투명한 캐릭터 창은 건드리지 않음
    assert "halftone.png" in theme.app_qss(theme.RETRO, "C:/x/halftone.png")


def test_character_qss():
    for t in (theme.RETRO, theme.CLASSIC):
        for qss in (theme.bubble_qss(t, "C:/x/scanlines.png"), theme.input_qss(t), t.badge):
            assert qss.count("{") == qss.count("}")
    assert "scanlines.png" in theme.bubble_qss(theme.RETRO, "C:/x/scanlines.png")
    assert "background-image" not in theme.bubble_qss(theme.CLASSIC, "C:/x/scanlines.png")


def test_colors_are_hex():
    for t in (theme.RETRO, theme.CLASSIC):
        for name in ("bubble_bg", "bubble_text", "bubble_sub", "accent", "accent_fill", "quiet"):
            assert re.fullmatch(r"#[0-9A-Fa-f]{6}", getattr(t, name)), (t.id, name)
    assert set(theme.palette_colors(theme.RETRO)) >= {"Window", "Text", "Highlight", "PlaceholderText"}


def test_accent_follows_theme():
    theme.set_current("retro")
    assert theme.accent() == "#D8FF00"
    theme.set_current("classic")
    assert theme.accent() == "#2F5E5A"


def test_chat_log_uses_theme_colors():
    from datetime import datetime
    e = LogEntry(datetime(2026, 12, 7, 9, 0), "user", "안녕")
    assert "#1f5fa8" in ChatLog.entry_html(e)
    assert "#D8FF00" in ChatLog.entry_html(e, colors=theme.RETRO.chat_colors)


def test_texture_assets_exist():
    from logic_core.paths import resource
    for name in ("scanlines.png", "halftone.png", "hazard.png"):
        assert resource("assets", "theme", name).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_mood_chips_cover_all_emotions():
    from logic_core.speech import EMOTION_STYLE
    for emotion in EMOTION_STYLE:
        text, qss = theme.mood_chip_qss(emotion)
        assert text and qss.count("{") == qss.count("}")
    assert theme.mood_chip_qss("unknown")[0] == theme.MOOD_CHIPS["neutral"][0]   # 모르는 감정은 기본 칩


def test_retro_has_hard_shadow():
    assert theme.RETRO.shadow and theme.RETRO.shadow_blur == 0 and theme.RETRO.shadow_offset > 0
    assert not theme.CLASSIC.shadow and not theme.CLASSIC.float_idle
