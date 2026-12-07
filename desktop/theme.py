"""화면 테마: '레트로 스트리트'(만화풍·네온·브라운관 감성)와 '클래식'(처음 디자인)."""

from __future__ import annotations

from dataclasses import dataclass, field

THEME_NAMES = {"retro": "레트로 스트리트 (만화풍·네온)", "classic": "클래식 (처음 디자인)"}
DEFAULT_THEME = "retro"

LIME, ORANGE, CYAN, PINK = "#D8FF00", "#FF5500", "#5CE1E6", "#FF5C77"
INK, BG, PANEL, CARD, GRAY = "#1E1E22", "#16161A", "#202026", "#2A2A32", "#9A9AA4"
CREAM = "#FAF8F2"
DISPLAY_FONT = "'Chakra Petch', 'Bahnschrift', 'Malgun Gothic'"


@dataclass(frozen=True)
class Theme:
    id: str
    bubble_bg: str
    bubble_border: str
    bubble_text: str
    bubble_sub: str
    speech_tag: str
    notice_text: str
    notice_mark: str
    radius: int
    shadow: str = ""
    shadow_blur: int = 0
    shadow_offset: int = 0
    notice_mark_color: str = ""
    input_bg: str = "#FFFFFF"
    input_text: str = "#1d2b2a"
    input_border: str = "#2F5E5A"
    input_focus: str = "#2F5E5A"
    badge: str = ""
    window_bg: str = ""
    panel_bg: str = ""
    text: str = ""
    quiet: str = "#7a8a89"
    accent: str = "#2F5E5A"
    accent_fill: str = "#2F5E5A"
    accent_on: str = "#FFFFFF"
    hot: str = "#C0392B"
    line: str = "#C8D3D1"
    font: str = ""
    float_idle: bool = False
    mood_chip: bool = False
    chat_colors: dict = field(default_factory=dict)


CLASSIC = Theme(
    id="classic",
    bubble_bg="#FFFDF5", bubble_border="#2F5E5A", bubble_text="#1d2b2a", bubble_sub="#5b6b6a",
    speech_tag="", notice_text="#2F5E5A", notice_mark="🔔", radius=14,
    input_bg="#FFFFFF", input_text="#1d2b2a", input_border="#2F5E5A", input_focus="#2F5E5A",
    badge="QLabel { background: #2F5E5A; color: #FFFDF5; border-radius: 9px; padding: 2px 7px; "
          "font-size: 12px; font-weight: bold; }",
)

RETRO = Theme(
    id="retro",
    bubble_bg=CREAM, bubble_border=INK, bubble_text=INK, bubble_sub="#26262B",
    speech_tag="color:#E85D04; font-weight:800; font-size:13px;",
    notice_text=INK, notice_mark="▲", notice_mark_color=ORANGE, radius=16,
    shadow=INK, shadow_blur=0, shadow_offset=3,
    input_bg=PANEL, input_text=CREAM, input_border=INK, input_focus=LIME,
    badge=(f"QLabel {{ background: {ORANGE}; color: {CREAM}; border: 2px solid #0F0F12; border-radius: 8px; "
           f"padding: 1px 6px; font-family: {DISPLAY_FONT}; font-size: 11px; font-weight: 800; }}"),
    window_bg=BG, panel_bg=PANEL, text=CREAM, quiet=GRAY, accent=LIME,
    accent_fill=LIME, accent_on=INK, hot=PINK, line="#0F0F12",
    font=DISPLAY_FONT, float_idle=True, mood_chip=True,
    chat_colors={"user": LIME, "bangboo": CYAN, "notice": ORANGE, "tool": GRAY,
                 "approval": "#C79BFF", "error": PINK, "time": "#787E88"},
)

THEMES = {"retro": RETRO, "classic": CLASSIC}
_current: Theme = CLASSIC

MOOD_CHIPS = {
    "neutral": ("● IDLE", LIME),
    "happy": ("★ HAPPY", CYAN),
    "excited": ("⚡ EXCITED", ORANGE),
    "sad": ("▼ SULKY", GRAY),
    "angry": ("▲ ANGRY", PINK),
    "confused": ("? HUH?", CYAN),
    "sleepy": ("zzz SLEEPY", GRAY),
}


def current() -> Theme:
    return _current


def set_current(name: str) -> Theme:
    global _current
    _current = THEMES.get(name, THEMES[DEFAULT_THEME])
    return _current


def accent() -> str:
    return _current.accent


def box_qss() -> str:
    """미리보기·상세 설명·검색 결과 박스용 테마 대응 스타일."""
    if _current.id == "retro":
        return (f"background-color: #18181D; color: {CREAM}; border: 2px solid #0F0F12; "
                f"border-radius: 10px; padding: 8px; font-weight: 600;")
    return "background:#FFFDF5; color:#1d2b2a; border:1px solid #9BB8B3; border-radius:6px; padding:6px;"


def mood_chip_qss(emotion: str) -> tuple[str, str]:
    text, color = MOOD_CHIPS.get(emotion, MOOD_CHIPS["neutral"])
    fg = CREAM if color in (PINK, GRAY, ORANGE) else INK
    return text, (f"QLabel {{ background: {color}; color: {fg}; border: 2px solid #0F0F12; border-radius: 9px; "
                  f"padding: 1px 7px; font-family: {DISPLAY_FONT}; font-size: 10px; font-weight: 800; }}")


# ── 캐릭터 창 ─────────────────────────────────────────────
def bubble_qss(t: Theme, scanlines: str = "") -> str:
    image = (f" background-image: url('{scanlines}'); background-repeat: repeat-xy;"
             if scanlines and t.id == "retro" else "")
    border = "2.5px" if t.id == "retro" else "2px"
    weight = " font-weight: 700;" if t.id == "retro" else ""
    return (f"QLabel {{ background-color: {t.bubble_bg};{image} border: {border} solid {t.bubble_border}; "
            f"border-radius: {t.radius}px; padding: 9px 11px; color: {t.bubble_text}; font-size: 13px;{weight} }}")


def input_qss(t: Theme) -> str:
    if t.id == "retro":
        return (f"QLineEdit {{ background: {t.input_bg}; color: {t.input_text}; border: 2px solid {t.input_border}; "
                f"border-radius: 12px; padding: 5px 10px; font-family: {DISPLAY_FONT}; font-size: 13px; font-weight: 600; }}"
                f" QLineEdit:focus {{ border-color: {t.input_focus}; }}")
    return (f"QLineEdit {{ background: {t.input_bg}; border: 2px solid {t.input_border}; border-radius: 12px; "
            f"padding: 4px 10px; font-size: 13px; }}")


# ── 설정·놀이·대화 기록 창 (앱 전체) ──────────────────────
def app_qss(t: Theme, halftone: str = "", hazard: str = "") -> str:
    if t.id != "retro":
        return ""
    dots = f" background-image: url('{halftone}'); background-repeat: repeat-xy;" if halftone else ""
    stripes = f" background-image: url('{hazard}'); background-repeat: repeat-x;" if hazard else ""
    f = t.font
    return f"""
QDialog, QMessageBox, #PlayWindow, #ChatLogWindow {{ background-color: {BG};{dots} }}
QDialog QLabel, #PlayWindow QLabel, #ChatLogWindow QLabel {{ background: transparent; color: {CREAM}; }}
QToolTip {{ background-color: {INK}; color: {LIME}; border: 2px solid #0F0F12; border-radius: 6px; padding: 5px; font-weight: 700; }}
QMenu {{ background-color: {PANEL}; color: {CREAM}; border: 2px solid #0F0F12;
        border-radius: 12px; padding: 6px; }}
QMenu::item {{ padding: 6px 20px 6px 12px; border-radius: 8px; font-weight: 700; }}
QMenu::item:selected {{ background-color: {LIME}; color: {INK}; }}
QMenu::item:disabled {{ color: {GRAY}; }}
QMenu::separator {{ height: 1px; background: #34343D; margin: 4px 8px; }}
QTabWidget::pane {{ border: 2px solid #0F0F12; border-radius: 0 12px 12px 12px;
                   background: {PANEL}; padding: 6px; }}
QTabBar::tab {{ background: #1A1A1F; color: {GRAY}; border: 2px solid #0F0F12; border-bottom: none;
               border-top-left-radius: 10px; border-top-right-radius: 10px; padding: 6px 13px; margin-right: 3px;
               font-family: {f}; font-weight: 700; }}
QTabBar::tab:selected {{ background: {LIME}; color: {INK}; }}
QTabBar::tab:hover:!selected {{ color: {CREAM}; background: {CARD}; }}
QPushButton {{ background-color: {CARD}; color: {CREAM}; border: 2px solid #0F0F12;
               border-bottom-width: 4px; border-radius: 10px; padding: 5px 14px; font-family: {f}; font-weight: 700; }}
QPushButton:hover {{ color: {LIME}; border-color: {LIME}; background-color: #32323B; }}
QPushButton:pressed, QPushButton:checked {{ background-color: {LIME}; color: {INK}; border-color: #0F0F12;
               border-top-width: 4px; border-bottom-width: 2px; }}
QPushButton:disabled {{ color: #5A5A64; background-color: #1A1A1F; border-bottom-width: 2px; }}
QPushButton:default {{ background-color: {LIME}; color: {INK}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QSpinBox, QDoubleSpinBox, QComboBox, QTimeEdit, QKeySequenceEdit {{
    background-color: #16161B; color: {CREAM}; border: 2px solid #0F0F12; border-radius: 9px; padding: 4px 8px;
    selection-background-color: {LIME}; selection-color: {INK}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {LIME}; }}
QComboBox QAbstractItemView {{ background-color: {PANEL}; color: {CREAM}; border: 2px solid #0F0F12;
    selection-background-color: {LIME}; selection-color: {INK}; }}
QTableWidget, QTableView, QListWidget, QTreeWidget {{ background-color: #16161B; alternate-background-color: #1C1C22;
    color: {CREAM}; gridline-color: #2B2B33; border: 2px solid #0F0F12; border-radius: 10px;
    selection-background-color: {LIME}; selection-color: {INK}; }}
QHeaderView::section {{ background-color: #121216; color: {LIME}; border: none; border-right: 1px solid #2B2B33;
    padding: 5px 6px; font-family: {f}; font-weight: 700; }}
QGroupBox {{ border: 2px solid #0F0F12; border-radius: 12px; margin-top: 16px; padding-top: 10px;
             background-color: #1A1A20; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 2px 10px; color: {INK}; background-color: {LIME};
                   border: 2px solid #0F0F12; border-radius: 8px; font-family: {f}; font-weight: 800; }}
QCheckBox, QRadioButton {{ color: {CREAM}; spacing: 8px; font-weight: 600; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; border: 2px solid #0F0F12;
    background: {CREAM}; }}
QCheckBox::indicator {{ border-radius: 5px; }}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {LIME}; }}
QSlider::groove:horizontal {{ height: 7px; background: #121216; border-radius: 4px; }}
QSlider::handle:horizontal {{ width: 16px; margin: -5px 0; background: {LIME}; border: 2px solid #0F0F12;
                             border-radius: 8px; }}
QProgressBar {{ background: #121216; border: 2px solid #0F0F12; border-radius: 8px; color: {CREAM}; text-align: center; font-weight: 700; }}
QProgressBar::chunk {{ border-radius: 6px; background: {LIME}; }}
QScrollBar:vertical {{ background: #16161B; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #3A3A44; min-height: 24px; border-radius: 5px; }}
QScrollBar::handle:vertical:hover {{ background: {LIME}; }}
QScrollBar:horizontal {{ background: #16161B; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #3A3A44; min-width: 24px; border-radius: 5px; }}
QScrollBar::handle:horizontal:hover {{ background: {LIME}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
#HazardStrip {{ border: 2px solid #0F0F12; border-radius: 8px; background-color: {LIME};{stripes} }}
QTabWidget#HudTabs::pane {{ border: none; background: transparent; padding: 0; }}
#NavScroll, #NavInner, #PageScroll {{ background: transparent; border: none; }}
#PlayHeader {{ color: {LIME}; font-family: {f}; font-weight: 800; font-size: 13px; }}
#PlayStatus {{ color: {INK}; background-color: {CREAM}; border: 2px solid #0F0F12;
               border-bottom-width: 4px; border-radius: 12px; padding: 7px 10px; font-weight: 700; }}
QPushButton#GameBtn {{ background-color: #26262E; color: {CREAM}; border: 3px solid #000000;
    border-right-width: 6px; border-bottom-width: 7px; border-radius: 18px; padding: 10px; }}
QPushButton#GameBtn:hover {{ background-color: {LIME}; color: {INK}; }}
QPushButton#GameBtn:pressed {{ background-color: {LIME}; color: {INK}; border-top-width: 6px; border-left-width: 5px;
    border-right-width: 3px; border-bottom-width: 3px; }}
QPushButton#GameBtn:disabled {{ background-color: #1A1A1F; color: #5A5A64; border-color: #0F0F12; }}
#ReactionBtnIdle {{ font-size: 18px; padding: 24px; background-color: {CARD}; color: {LIME}; }}
#ReactionBtnWait {{ font-size: 18px; padding: 24px; background-color: {PINK}; color: {CREAM}; }}
#ReactionBtnGo {{ font-size: 20px; padding: 24px; background-color: {LIME}; color: {INK}; }}
"""


def palette_colors(t: Theme) -> dict[str, str]:
    if t.id != "retro":
        return {}
    return {"Window": BG, "WindowText": CREAM, "Base": "#16161B", "AlternateBase": "#1C1C22",
            "Text": CREAM, "Button": CARD, "ButtonText": CREAM, "ToolTipBase": INK,
            "ToolTipText": LIME, "Highlight": LIME, "HighlightedText": INK,
            "PlaceholderText": "#787E88", "Link": CYAN, "BrightText": CREAM}