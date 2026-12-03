"""전역 단축키: 키 해석, 동작 계획, 설정, 터미널 보호, 선택한 글 복사."""

import pytest

from desktop.ui_logic import HOTKEY_MESSAGES, TAB_HOTKEY, settings_target
from logic_core.hotkeys import (
    ACTIONS, MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, HotkeyError, HotkeySettings, HotkeyThread, copy_selection,
    is_terminal, parse_hotkey, plan,
)
from logic_core.settings import Settings


@pytest.mark.parametrize("text, mods, key, shown", [
    ("Ctrl+Alt+B", MOD_CONTROL | MOD_ALT, "B", "Ctrl+Alt+B"),
    ("alt + ctrl + b", MOD_CONTROL | MOD_ALT, "B", "Ctrl+Alt+B"),
    ("Meta+Shift+F9", MOD_WIN | MOD_SHIFT, "F9", "Shift+Win+F9"),
    ("Ctrl+F12", MOD_CONTROL, "F12", "Ctrl+F12"),
    ("Shift+F3", MOD_SHIFT, "F3", "Shift+F3"),
    ("Ctrl+Alt+1", MOD_CONTROL | MOD_ALT, "1", "Ctrl+Alt+1"),
    ("Win+Alt+Space", MOD_WIN | MOD_ALT, "Space", "Alt+Win+Space"),
])
def test_parse_hotkey(text, mods, key, shown):
    hk = parse_hotkey(text)
    assert (hk.mods, hk.key, str(hk)) == (mods, key, shown)
    assert parse_hotkey(str(hk)) == hk                 # 저장했다 다시 읽어도 같음


@pytest.mark.parametrize("text, msg", [
    ("", "정해"), ("B", "Ctrl, Alt, Win"), ("Shift+B", "Ctrl, Alt, Win"), ("F5", "F키만"),
    ("Ctrl+Alt", "글자·숫자"), ("Ctrl+Alt+Enter", "쓸 수 없어요"), ("Hyper+B", "Ctrl·Alt"),
    ("Ctrl+C", "늘 쓰는"), ("Alt+F4", "늘 쓰는"), ("Win+L", "늘 쓰는"), ("Ctrl++", r"'\+'"),
])
def test_parse_hotkey_rejects(text, msg):
    with pytest.raises(HotkeyError, match=msg):
        parse_hotkey(text)


def test_defaults_are_valid_and_distinct():
    keys, problems = plan(HotkeySettings())
    assert problems == {} and len(keys) == len(ACTIONS) and len(set(keys.values())) == len(ACTIONS)


def test_plan_skips_blank_and_reports_problems():
    s = HotkeySettings()
    s.keys["talk"] = ""
    s.keys["toggle"] = "Ctrl+C"
    s.keys["log"] = "Ctrl+Alt+S"                       # 요약과 같은 키
    keys, problems = plan(s)
    assert "talk" not in keys and "talk" not in problems
    assert "늘 쓰는" in problems["toggle"]
    assert "요약" in problems["log"] and keys["summarize"] == parse_hotkey("Ctrl+Alt+S")


def test_settings_roundtrip_and_defaults(tmp_path):
    assert HotkeySettings.from_dict(None).enabled is False
    h = HotkeySettings.from_dict({"enabled": True, "copy_selection": False,
                                  "keys": {"talk": "Ctrl+Alt+K", "unknown": "Ctrl+Alt+Z", "log": None}})
    assert h.enabled and not h.copy_selection and h.keys["talk"] == "Ctrl+Alt+K" and h.keys["log"] == ""
    assert "unknown" not in h.keys and h.keys["focus"] == "Ctrl+Alt+F"
    assert HotkeySettings.from_dict(h.to_dict()) == h
    s = Settings(path=tmp_path / "settings.json")
    s.hotkeys = h
    s.save()
    assert Settings.load(tmp_path / "settings.json").hotkeys == h


@pytest.mark.parametrize("cls, exe, term", [
    ("ConsoleWindowClass", "", True),
    ("CASCADIA_HOSTING_WINDOW_CLASS", r"C:\x\WindowsTerminal.exe", True),
    ("Chrome_WidgetWin_1", r"C:\Program Files\Microsoft VS Code\Code.exe", False),
    ("Chrome_WidgetWin_1", r"C:\Users\me\AppData\Local\Programs\Tabby\Tabby.exe", True),
    ("Notepad", r"C:\Windows\notepad.exe", False),
    ("OpusApp", r"C:\Office\WINWORD.EXE", False),
])
def test_is_terminal(cls, exe, term):
    assert is_terminal(cls, exe) is term


class FakeKeys:
    def __init__(self, held=0, copies=True):
        self.held, self.copies, self.seq, self.pressed = held, copies, 10, 0

    def mods_down(self):
        if self.held > 0:
            self.held -= 1
            return True
        return False

    def press(self):
        self.pressed += 1
        if self.copies:
            self.seq += 1


def run_copy(fk, ok=True, **kw):
    return copy_selection(lambda: ok, mods_down=fk.mods_down, seq=lambda: fk.seq, press=fk.press,
                          sleep=lambda s: None, **kw)


def test_copy_selection_waits_for_release_then_copies():
    fk = FakeKeys(held=3)
    assert run_copy(fk) == "copied" and fk.pressed == 1 and fk.held == 0


def test_copy_selection_never_presses_in_terminal():
    fk = FakeKeys()
    assert run_copy(fk, ok=False) == "skipped" and fk.pressed == 0


def test_copy_selection_unchanged_and_busy():
    fk = FakeKeys(copies=False)
    assert run_copy(fk, wait_copy=0.05) == "unchanged" and fk.pressed == 1
    fk = FakeKeys(held=10**9)
    assert run_copy(fk, wait_release=0.05) == "busy" and fk.pressed == 0


def test_hotkey_thread_is_noop_without_keys():
    t = HotkeyThread(lambda a: None)
    t.start({})
    assert t.registered == {} and t.failed == {}
    t.stop()


@pytest.mark.parametrize("text", ["단축키 설정 열어줘", "단축키 바꾸고 싶어", "핫키 설정 보여줘", "/hotkey", "/단축키"])
def test_hotkey_tab_phrases(text):
    assert settings_target(text) == TAB_HOTKEY


def test_hotkey_messages_cover_message_actions():
    message_actions = {"summarize", "translate", "polish", "page", "screen"}
    assert set(HOTKEY_MESSAGES) == message_actions
    assert {a.id for a in ACTIONS if a.copies_selection} == {"summarize", "translate", "polish"}
