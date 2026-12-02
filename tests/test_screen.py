"""화면 설명 테스트: 무엇을 찍을지, 그림 줄이기·인코딩, 도구(가짜 화면), 그림이 Claude에게 가는 형식, 기억에 안 남기."""

import base64
import io
import json

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from logic_core.core import LLMResponse, LogicCore, ToolCall  # noqa: E402
from logic_core.screen import ScreenSettings, WindowInfo, clip, encode, make_screen_tool, plan_capture  # noqa: E402
from logic_core.settings import Settings  # noqa: E402
from logic_core.tools import ToolError, ToolOutput, ToolRegistry, format_args  # noqa: E402
from tests.test_core import FakeLLM  # noqa: E402

MON = (0, 0, 1920, 1080)
WIN = WindowInfo(100, "보고서.xlsx - Excel", (100, 50, 1100, 850), MON)


def test_plan_capture():
    assert plan_capture("window", WIN) == ((100, 50, 1100, 850), "'보고서.xlsx - Excel' 창")
    assert plan_capture("screen", WIN) == (MON, "'보고서.xlsx - Excel' 창이 있는 모니터 전체")
    minimized = WindowInfo(1, "메모장", (-32000, -32000, -31800, -31970), MON, minimized=True)
    assert plan_capture("window", minimized)[0] == MON                       # 작아진 창은 모니터 전체
    half_off = WindowInfo(1, "", (1800, 900, 2600, 1500), MON)
    assert plan_capture("window", half_off) == ((1800, 900, 1920, 1080), "'제목 없는 창' 창")   # 화면 밖은 잘라냄
    with pytest.raises(ToolError, match="어떤 화면"):
        plan_capture("window", None)


def test_clip():
    assert clip((0, 0, 10, 10), MON) is None                                 # 너무 작음
    assert clip((-50, -50, 500, 500), MON) == (0, 0, 500, 500)


def test_encode_shrinks_and_is_jpeg():
    img, size = encode(Image.new("RGBA", (3840, 2160), (10, 20, 30, 255)))
    assert size == (1568, 882) and img["media_type"] == "image/jpeg"
    assert base64.b64decode(img["data"])[:2] == b"\xff\xd8"                  # JPEG 시작
    small, size = encode(Image.new("RGB", (800, 600)))
    assert size == (800, 600)                                                # 작은 건 그대로


def test_screen_tool_with_fake_screen():
    grabbed, hidden = [], []
    tool = make_screen_tool(
        lambda: WIN, lambda: ScreenSettings("approve"),
        grab_fn=lambda box: grabbed.append(box) or Image.new("RGB", (box[2] - box[0], box[3] - box[1]), "white"),
        hide_own_windows=lambda f: hidden.append(1) or f(),
    )
    assert tool.permission == "approve"
    assert tool.action_text({}) == "'보고서.xlsx - Excel' 창을(를) 찍어서 Claude에게 보여 줄게요. (파일로 저장하지 않아요)"
    out = tool.func({})
    assert isinstance(out, ToolOutput) and grabbed == [(100, 50, 1100, 850)] and hidden == [1]
    assert "1000×800" in out.text and "민감한 정보" in out.text and len(out.images) == 1
    tool.func({"target": "screen"})
    assert grabbed[-1] == MON
    assert make_screen_tool(lambda: WIN, lambda: ScreenSettings("notify")).permission == "notify"


def test_screen_tool_capture_failure():
    def boom(_box):
        raise OSError("화면 잠김")
    tool = make_screen_tool(lambda: WIN, lambda: ScreenSettings(), grab_fn=boom)
    with pytest.raises(ToolError, match="찍지 못했어요"):
        tool.func({})


def test_registry_keeps_images():
    reg = ToolRegistry()
    reg.register(make_screen_tool(lambda: WIN, lambda: ScreenSettings("notify"),
                                  grab_fn=lambda b: Image.new("RGB", (400, 300))))
    notices = []
    r = reg.execute("look_at_screen", {}, approver=lambda m: False, notifier=notices.append)
    assert not r.is_error and len(r.images) == 1 and notices                # 알리고 바로 찍기
    reg2 = ToolRegistry()
    reg2.register(make_screen_tool(lambda: WIN, lambda: ScreenSettings("approve"),
                                   grab_fn=lambda b: pytest.fail("허락 없이 찍으면 안 됨")))
    assert "허락하지 않아서" in reg2.execute("look_at_screen", {}, approver=lambda m: False, notifier=print).content


def test_core_sends_image_to_claude_but_not_to_memory(tmp_path):
    reg = ToolRegistry()
    reg.register(make_screen_tool(lambda: WIN, lambda: ScreenSettings("notify"),
                                  grab_fn=lambda b: Image.new("RGB", (400, 300), "red")))
    llm = FakeLLM(
        LLMResponse("", tool_calls=[ToolCall("t1", "look_at_screen", {})], content=[{"type": "tool_use", "id": "t1"}]),
        {"subtitle": "엑셀 보고서 화면이에요.", "emotion": "happy", "user_event": "chat", "remember": []},
    )
    core = LogicCore(llm, data_dir=tmp_path, tools=reg, approver=lambda m: True, notifier=lambda m: None)
    reply = core.talk("이 화면 뭐야?")
    assert reply.subtitle == "엑셀 보고서 화면이에요."
    result = llm.calls[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result"
    kinds = [c["type"] for c in result["content"]]
    assert kinds == ["text", "image"] and result["content"][1]["source"]["media_type"] == "image/jpeg"
    saved = json.dumps(core.memory.short.to_messages(), ensure_ascii=False)
    assert "base64" not in saved and len(saved) < 3000                       # 그림은 기억에 남기지 않음


def test_format_args():
    assert format_args({"path": "E:\\Workplace\\bangboo", "n": 3}) == "path: E:\\Workplace\\bangboo, n: 3"
    assert format_args({}) == "(없음)"
    assert format_args({"x": "가" * 500}).endswith("…")


def test_screen_permission_setting(tmp_path):
    s = Settings.load(tmp_path / "settings.json")
    assert s.general.screen_permission == "approve"
    s.general.screen_permission = "notify"
    s.save()
    assert Settings.load(tmp_path / "settings.json").general.screen_permission == "notify"


def test_which_windows_count_as_what_the_owner_was_looking_at():
    from logic_core.screen import is_capturable
    ok = dict(title="CDN | 토스페이먼츠 - Chrome", visible=True, cloaked=False, pid=100, own_pid=1)
    assert is_capturable("Chrome_WidgetWin_1", **ok)
    for shell in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "Windows.UI.Core.CoreWindow"):
        assert not is_capturable(shell, **ok), shell                       # 작업 표시줄·바탕 화면·시작 메뉴
    assert not is_capturable("Chrome_WidgetWin_1", **{**ok, "pid": 1})     # 방부 자신
    assert not is_capturable("Chrome_WidgetWin_1", **{**ok, "visible": False})
    assert not is_capturable("Chrome_WidgetWin_1", **{**ok, "cloaked": True})   # 다른 가상 데스크톱
    assert not is_capturable("SomePopup", **{**ok, "title": "  "})
