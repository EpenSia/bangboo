"""'지금 보는 페이지' 읽기: 주인이 보던 브라우저 창의 주소를 알아내서 그 페이지 글을 읽는다.

브라우저 바깥에서 지금 탭의 주소를 알 공식 방법이 없어서, 주인이 손으로 하는 것과 똑같이
그 창으로 넘어가 Ctrl+L(주소창) → Ctrl+C(복사) → Esc 를 누르고, 원래 클립보드 내용은 되돌려 놓는다.

안전 원칙
- 알려진 브라우저(크롬·엣지·웨일·파이어폭스 등) 창에서만 한다. 다른 프로그램에서 Ctrl+L은 다른 뜻일 수 있다.
- 주소는 Claude가 지어낸 것이 아니라 주인 브라우저에서 온 것이고, 읽기 전 검사(내부망 막기)는 똑같이 한다.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable

from logic_core.screen import WindowInfo, window_pid
from logic_core.tools import Tool, ToolError
from logic_core.webpage import Fetcher, fetch, format_page, read_page

BROWSERS = {
    "chrome.exe": "Chrome", "msedge.exe": "Edge", "whale.exe": "Whale", "firefox.exe": "Firefox",
    "brave.exe": "Brave", "opera.exe": "Opera", "vivaldi.exe": "Vivaldi", "naverwhale.exe": "Whale",
}


def browser_name(exe_path: str) -> str | None:
    return BROWSERS.get(os.path.basename((exe_path or "").replace("\\", "/")).lower())


# ── Windows 부품 ──────────────────────────────────────────
def process_path(pid: int) -> str:
    if sys.platform != "win32" or not pid:
        return ""
    k32 = ctypes.windll.kernel32
    handle = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(buf))
        return buf.value if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else ""
    finally:
        k32.CloseHandle(handle)


def window_browser(hwnd: int) -> str | None:
    return browser_name(process_path(window_pid(hwnd)))


VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN, VK_ESCAPE = 0x11, 0x10, 0x12, 0x5B, 0x5C, 0x1B
KEYUP = 0x0002


def _key(vk: int, up: bool = False) -> None:
    ctypes.windll.user32.keybd_event(vk, 0, KEYUP if up else 0, 0)


def press_combo(*vks: int) -> None:
    for vk in vks:
        _key(vk)
    for vk in reversed(vks):
        _key(vk, up=True)


def focus_window(hwnd: int, wait: float = 1.0) -> bool:
    u = ctypes.windll.user32
    for vk in (VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN, VK_CONTROL):    # 혹시 눌린 채인 보조 키는 떼기
        _key(vk, up=True)
    u.SetForegroundWindow(hwnd)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if u.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.05)
    return False


@dataclass
class Keys:
    """키 누르기 (테스트에서는 가짜를 넣음)."""
    focus: Callable[[int], bool] = focus_window
    copy_address: Callable[[], None] = lambda: (press_combo(VK_CONTROL, ord("L")), time.sleep(0.12),
                                                press_combo(VK_CONTROL, ord("C")), time.sleep(0.08),
                                                press_combo(VK_ESCAPE))


@dataclass
class ClipboardOps:
    """클립보드 잠깐 빌려 쓰기 (desktop이 GUI 스레드에서 실행되게 감싸서 넣어 줌)."""
    save: Callable[[], Any]
    restore: Callable[[Any], None]
    clear: Callable[[], None]
    text: Callable[[], str]


def copy_page_url(win: WindowInfo, keys: Keys, clip: ClipboardOps, wait: float = 1.0) -> str:
    """주소창에서 주소를 복사해 온다. 클립보드는 원래대로 되돌린다."""
    saved = clip.save()
    try:
        clip.clear()
        if not keys.focus(win.hwnd):
            raise ToolError("브라우저 창으로 넘어가지 못했어요. 브라우저를 한 번 클릭한 뒤 다시 불러 주세요.")
        keys.copy_address()
        end = time.monotonic() + wait
        url = ""
        while True:
            url = (clip.text() or "").strip()
            if url or time.monotonic() >= end:
                break
            time.sleep(0.05)
    finally:
        try:
            clip.restore(saved)
        except Exception:
            pass
    if not url:
        raise ToolError("주소창에서 주소를 가져오지 못했어요. 주소창을 클릭해 Ctrl+C로 복사한 뒤 '복사한 주소 요약해줘'라고 해 주세요.")
    if "://" not in url and "." in url.split("/", 1)[0] and " " not in url:
        url = "https://" + url                     # 일부 브라우저는 'https://'를 빼고 보여 줌
    if not url.lower().startswith(("http://", "https://")):
        raise ToolError("지금 탭은 일반 웹 페이지가 아니에요 (설정·새 탭·파일 등). 화면을 보고 설명하려면 '이 화면 뭐야?'라고 해 주세요.")
    return url


def make_current_page_tool(
    last_window: Callable[[], WindowInfo | None],
    clip: ClipboardOps,
    keys: Keys | None = None,
    which_browser: Callable[[int], str | None] = window_browser,
    fetcher: Fetcher = fetch,
) -> Tool:
    keys = keys or Keys()

    def target() -> tuple[WindowInfo, str]:
        win = last_window()
        if win is None:
            raise ToolError("어떤 창을 보고 있었는지 모르겠어요. 읽을 페이지를 한 번 클릭한 뒤 다시 불러 주세요.")
        name = which_browser(win.hwnd)
        if not name:
            raise ToolError(f"보던 창('{win.title or '제목 없음'}')이 브라우저가 아니에요. "
                            "화면을 보고 설명하려면 look_at_screen을 쓰세요.")
        if win.minimized:
            raise ToolError("브라우저 창이 작아져(최소화) 있어요. 창을 띄운 뒤 다시 불러 주세요.")
        return win, name

    def describe(_args: dict) -> str:
        try:
            win, name = target()
        except ToolError as e:
            return f"지금 보는 페이지를 읽으려 했지만: {e}"
        return (f"'{win.title}' ({name}) 탭의 주소를 복사해서 그 페이지 글을 읽을게요. "
                "잠깐 그 창으로 넘어가요. (클립보드는 원래대로 돌려놓아요)")

    def run(_args: dict) -> str:
        win, _name = target()
        url = copy_page_url(win, keys, clip)
        try:
            return format_page(read_page(url, fetcher))
        except ToolError as e:
            raise ToolError(f"{e} (주소: {url}) 로그인해야 보이는 페이지라면 look_at_screen으로 화면을 보고 설명하세요.") from e

    return Tool(
        name="read_current_page",
        description=("주인이 지금(말을 건 순간) 브라우저에서 보던 탭의 페이지 글 전체를 읽는다. '이 페이지 요약해줘', "
                     "'지금 보는 글 정리해줘'처럼 보던 웹 페이지 내용을 원할 때 쓴다. 화면에 보이는 부분만이 아니라 "
                     "페이지 글 전체를 읽는다. 로그인해야 보이는 페이지는 못 읽으니 그때는 look_at_screen을 쓴다."),
        input_schema={"type": "object", "properties": {}},
        func=run, permission="notify", describe_action=describe,
    )
