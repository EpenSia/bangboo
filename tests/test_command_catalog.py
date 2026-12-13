"""'/' 명령 목록: 한국어 별칭, 개발자 모드, 자동완성, 도움말."""

from desktop import command_catalog as cc
from desktop.ui_logic import PLAY_COMMANDS, QUIT_COMMANDS, SETTINGS_COMMANDS, TAB_COMMANDS, CHAT_LOG_COMMANDS
from logic_core.settings import GeneralSettings


def test_korean_alias_becomes_original_name():
    assert cc.canonical("/방해금지") == "/dnd"
    assert cc.canonical("/조용히") == "/dnd"
    assert cc.canonical("/알림 취소 1") == "/reminders 취소 1"
    assert cc.canonical("/사용량") == "/usage"
    assert cc.canonical("/집중 50 10") == "/focus 50 10"


def test_canonical_leaves_other_text_alone():
    assert cc.canonical("방해하지 마") == "방해하지 마"
    assert cc.canonical("/없는명령 1") == "/없는명령 1"
    assert cc.canonical("  /DND  ") == "/dnd"


def test_every_command_and_alias_is_unique():
    names = [n.lower() for c in cc.CATALOG for n in (c.name, *c.aliases)]
    assert len(names) == len(set(names))


def test_dev_commands_hidden_unless_dev_mode():
    normal = {insert for insert, _ in cc.completions(dev_mode=False)}
    dev = {insert for insert, _ in cc.completions(dev_mode=True)}
    for name in ("/notice", "/energy", "/debug", "/state"):
        assert name not in normal and name in dev
        assert cc.is_dev_command(name + " charge 50%")
    assert "/dnd" in normal and "/방해금지" in normal
    assert not cc.is_dev_command("/dnd")


def test_completion_rows_show_description():
    rows = dict(cc.completions(dev_mode=True))
    assert "방해 금지" in rows["/dnd"]
    assert "(= /dnd)" in rows["/방해금지"]
    assert "[개발자]" in rows["/notice"]
    assert "/settings" not in rows           # 영어 별칭은 목록에 안 띄움 (입력은 됨)


def test_commands_with_arguments_keep_space():
    args = cc.needs_args(dev_mode=False)
    assert {"/focus", "/집중", "/reminders", "/알림"} <= args
    assert "/dnd" not in args
    assert "/energy" not in args and "/energy" in cc.needs_args(dev_mode=True)


def test_help_text():
    normal = cc.help_text(dev_mode=False)
    assert "/dnd · /방해금지 · /조용히" in normal and "/notice" not in normal and "개발자 모드" in normal
    dev = cc.help_text(dev_mode=True)
    assert "[개발자 모드]" in dev and "/notice" in dev and "/energy charge 50%" in dev


def test_unknown_text_hints():
    msg = cc.unknown_text("/dn", dev_mode=False)
    assert "모르는 명령" in msg and "/dnd" in msg
    assert "개발자 모드" in cc.unknown_text("/notice", dev_mode=False)


def test_every_catalog_command_is_handled_somewhere():
    """목록에 있는 명령이 실제로 어딘가에서 처리되는지 (자동완성에 떴는데 '모르는 명령'이 되지 않게)."""
    run_command = {"/help", "/quit", "/hide", "/usage", "/notice", "/dnd", "/focus", "/mute", "/listen", "/debug",
                   "/state", "/energy", "/tools", "/reminders"}
    handled = run_command | set(TAB_COMMANDS) | SETTINGS_COMMANDS | set(PLAY_COMMANDS) | QUIT_COMMANDS | CHAT_LOG_COMMANDS
    for c in cc.CATALOG:
        assert c.name in handled, c.name


def test_dev_mode_setting_round_trip():
    assert GeneralSettings().dev_mode is False
    assert GeneralSettings.from_dict({"dev_mode": True}).dev_mode is True
    assert GeneralSettings.from_dict({}).dev_mode is False
    assert GeneralSettings.from_dict(GeneralSettings(dev_mode=True).to_dict()).dev_mode is True
