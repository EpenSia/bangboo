"""전역 단축키: 어느 프로그램을 쓰고 있든 키 하나로 방부를 부른다.

- 기본은 꺼짐. 오피스·게임 단축키와 겹칠 수 있어서 주인이 설정 창 '단축키' 탭에서 켜고, 키도 직접 정한다.
- Ctrl·Alt·Win 중 하나 이상 + 글자/숫자/F키. (Shift만, 또는 키 하나만은 다른 프로그램 입력을 빼앗아서 막음)
- 다른 프로그램이 이미 쓰는 조합이면 Windows가 등록을 거절 → 탭에 '다른 프로그램이 쓰는 중'으로 보여 줌.
- '선택한 글 자동 복사': 요약·번역·다듬기 단축키를 누르면, 보고 있던 창에서 Ctrl+C를 대신 눌러 선택한 글을 가져온다.
  단, 명령 프롬프트·터미널에서는 Ctrl+C가 '실행 중인 것 멈추기'라서 절대 누르지 않는다.

여기는 테스트하기 쉬운 순수 로직 + Windows 등록 부품(ctypes). Qt 연결은 desktop/hotkeys.py.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
MOD_NAMES = [(MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift"), (MOD_WIN, "Win")]
_MOD_ALIASES = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT,
                "win": MOD_WIN, "meta": MOD_WIN, "windows": MOD_WIN, "super": MOD_WIN}

# 이름 → 가상 키 코드
KEYS: dict[str, int] = {chr(c): c for c in range(ord("A"), ord("Z") + 1)}
KEYS.update({str(d): 0x30 + d for d in range(10)})
KEYS.update({f"F{n}": 0x6F + n for n in range(1, 13)})
KEYS.update({"Space": 0x20, "Insert": 0x2D, "Home": 0x24, "End": 0x23, "PgUp": 0x21, "PgDown": 0x22,
             "Pause": 0x13, "`": 0xC0, ";": 0xBA, "/": 0xBF, ".": 0xBE, ",": 0xBC})
_KEY_ALIASES = {"spacebar": "Space", "ins": "Insert", "pageup": "PgUp", "pagedown": "PgDown", "pgdn": "PgDown",
                "backtick": "`", "grave": "`"}

# Windows·자주 쓰는 프로그램이 이미 쓰는 조합 (등록은 되더라도 그 프로그램에서 안 먹게 되므로 막음)
RESERVED = {
    "Ctrl+Alt+Delete", "Alt+F4", "Alt+Tab", "Ctrl+Shift+Escape", "Win+L", "Win+D", "Win+E", "Win+R", "Win+Tab",
    "Win+V", "Win+Shift+S", "Win+I", "Win+A", "Win+N", "Win+S", "Win+X", "Win+P", "Win+K", "Win+H", "Win+.",
    "Ctrl+C", "Ctrl+V", "Ctrl+X", "Ctrl+Z", "Ctrl+Y", "Ctrl+A", "Ctrl+S", "Ctrl+F", "Ctrl+P", "Ctrl+N", "Ctrl+O",
    "Ctrl+W", "Ctrl+T", "Ctrl+Shift+T", "Ctrl+Shift+N", "Ctrl+Shift+C", "Ctrl+Shift+V", "Alt+Space",
}


class HotkeyError(ValueError):
    pass


@dataclass(frozen=True)
class Hotkey:
    mods: int
    key: str

    @property
    def vk(self) -> int:
        return KEYS[self.key]

    def __str__(self) -> str:
        return "+".join([name for flag, name in MOD_NAMES if self.mods & flag] + [self.key])


def parse_hotkey(text: str) -> Hotkey:
    """'Ctrl+Alt+B', 'ctrl + alt + b', 'Meta+Shift+F9'(Qt 표기) → Hotkey. 잘못됐으면 HotkeyError."""
    parts = [p.strip() for p in (text or "").replace(" ", "").split("+")]
    if len(parts) >= 2 and parts[-1] == "" and parts[-2] == "":   # 'Ctrl++' 같은 꼴
        raise HotkeyError("'+' 키는 쓸 수 없어요.")
    parts = [p for p in parts if p]
    if not parts:
        raise HotkeyError("키를 정해 주세요.")
    mods = 0
    for p in parts[:-1]:
        flag = _MOD_ALIASES.get(p.lower())
        if flag is None:
            raise HotkeyError(f"'{p}'은(는) Ctrl·Alt·Shift·Win이 아니에요.")
        mods |= flag
    raw = parts[-1]
    if raw.lower() in _MOD_ALIASES:
        raise HotkeyError("Ctrl·Alt 같은 키 말고 글자·숫자·F키를 하나 더 눌러 주세요.")
    key = _KEY_ALIASES.get(raw.lower(), raw.upper() if len(raw) == 1 else raw[:1].upper() + raw[1:])
    if key not in KEYS:
        raise HotkeyError(f"'{raw}' 키는 쓸 수 없어요. 글자, 숫자, F1~F12 중에서 골라 주세요.")
    hk = Hotkey(mods, key)
    if not mods & (MOD_CONTROL | MOD_ALT | MOD_WIN) and not key.startswith("F"):
        raise HotkeyError("Ctrl, Alt, Win 중 하나는 같이 눌러야 해요. (안 그러면 다른 프로그램에 글을 칠 수 없어요)")
    if not mods and key.startswith("F"):
        raise HotkeyError("F키만 쓰면 다른 프로그램에서 그 키를 못 써요. Ctrl·Alt·Win 중 하나를 같이 눌러 주세요.")
    if str(hk) in RESERVED:
        raise HotkeyError(f"{hk}은(는) Windows나 다른 프로그램이 늘 쓰는 키예요. 다른 조합을 골라 주세요.")
    return hk


# ── 동작 ──────────────────────────────────────────────────
@dataclass(frozen=True)
class HotkeyAction:
    id: str
    label: str
    default: str
    copies_selection: bool = False    # 선택한 글을 먼저 복사해 오는 동작인가


ACTIONS = [
    HotkeyAction("talk", "말 걸기 (입력창 열기)", "Ctrl+Alt+B"),
    HotkeyAction("toggle", "보이기 / 숨기기", "Ctrl+Alt+H"),
    HotkeyAction("summarize", "선택한(복사한) 글 요약", "Ctrl+Alt+S", copies_selection=True),
    HotkeyAction("translate", "선택한(복사한) 글 번역", "Ctrl+Alt+T", copies_selection=True),
    HotkeyAction("polish", "선택한(복사한) 글 다듬기", "Ctrl+Alt+P", copies_selection=True),
    HotkeyAction("page", "지금 보는 페이지 요약", "Ctrl+Alt+U"),
    HotkeyAction("screen", "이 화면 설명 (\"이 화면 뭐야?\")", "Ctrl+Alt+Q"),
    HotkeyAction("focus", "집중 모드 시작 / 끝내기", "Ctrl+Alt+F"),
    HotkeyAction("log", "대화 기록 창", "Ctrl+Alt+G"),
]
ACTION_BY_ID = {a.id: a for a in ACTIONS}


@dataclass
class HotkeySettings:
    enabled: bool = False
    copy_selection: bool = True
    keys: dict[str, str] = field(default_factory=lambda: {a.id: a.default for a in ACTIONS})

    @classmethod
    def from_dict(cls, data: dict | None) -> "HotkeySettings":
        data = data or {}
        keys = {a.id: a.default for a in ACTIONS}
        raw = data.get("keys")
        if isinstance(raw, dict):
            for action_id, value in raw.items():
                if action_id in keys:
                    keys[action_id] = str(value or "")
        return cls(enabled=bool(data.get("enabled", False)), copy_selection=bool(data.get("copy_selection", True)),
                   keys=keys)

    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "copy_selection": self.copy_selection, "keys": dict(self.keys)}


def plan(settings: HotkeySettings) -> tuple[dict[str, Hotkey], dict[str, str]]:
    """등록할 단축키 {동작: Hotkey}와 문제 {동작: 이유}. 빈 칸은 '안 씀'이라 건너뜀. 같은 키를 두 번 쓰면 뒤의 것이 문제."""
    ok: dict[str, Hotkey] = {}
    problems: dict[str, str] = {}
    used: dict[Hotkey, str] = {}
    for action in ACTIONS:
        text = settings.keys.get(action.id, "").strip()
        if not text:
            continue
        try:
            hk = parse_hotkey(text)
        except HotkeyError as e:
            problems[action.id] = str(e)
            continue
        if hk in used:
            problems[action.id] = f"'{ACTION_BY_ID[used[hk]].label}'과(와) 같은 키예요."
            continue
        used[hk] = action.id
        ok[action.id] = hk
    return ok, problems


# ── 선택한 글 복사: 터미널에서는 절대 Ctrl+C를 누르지 않음 ─────
TERMINAL_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow", "mintty",
                    "VirtualConsoleClass", "PuTTY", "KiTTY"}
TERMINAL_EXES = {"windowsterminal.exe", "wt.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe",
                 "openconsole.exe", "putty.exe", "kitty.exe", "mintty.exe", "wezterm-gui.exe", "alacritty.exe",
                 "hyper.exe", "tabby.exe", "mobaxterm.exe", "xshell.exe", "securecrt.exe", "conemu64.exe", "conemu.exe"}


def is_terminal(class_name: str, exe_path: str) -> bool:
    exe = (exe_path or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    return class_name in TERMINAL_CLASSES or exe in TERMINAL_EXES


# ── Windows: 등록 스레드 ──────────────────────────────────
WM_HOTKEY, WM_QUIT, WM_APP = 0x0312, 0x0012, 0x8000


class HotkeyThread:
    """RegisterHotKey는 등록한 스레드의 메시지 큐로 알림이 오므로, 전용 스레드에서 등록하고 기다린다.
    on_press(동작 id)는 이 스레드에서 불리니, 받는 쪽(Qt)은 신호로 넘겨야 한다."""

    def __init__(self, on_press: Callable[[str], None]):
        self.on_press = on_press
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self.registered: dict[str, Hotkey] = {}
        self.failed: dict[str, str] = {}
        self._ready = threading.Event()

    def start(self, keys: dict[str, Hotkey]) -> None:
        self.stop()
        if sys.platform != "win32" or not keys:
            self.registered, self.failed = {}, {}
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, args=(dict(keys),), name="bangboo-hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(2.0)            # 등록 결과(성공·실패)를 알고 나서 돌아감

    def stop(self) -> None:
        if self._thread is not None and self._thread.is_alive() and self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(2.0)
        self._thread = None
        self._thread_id = 0

    def _run(self, keys: dict[str, Hotkey]) -> None:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)   # 이 스레드의 메시지 큐 만들기
        ids: dict[int, str] = {}
        self.registered, self.failed = {}, {}
        for n, (action_id, hk) in enumerate(keys.items(), start=1):
            if user32.RegisterHotKey(None, n, hk.mods | MOD_NOREPEAT, hk.vk):
                ids[n] = action_id
                self.registered[action_id] = hk
            else:
                self.failed[action_id] = "다른 프로그램이 이미 쓰는 키예요. 다른 조합을 골라 주세요."
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam in ids:
                    try:
                        self.on_press(ids[msg.wParam])
                    except Exception:
                        pass
        finally:
            for n in ids:
                user32.UnregisterHotKey(None, n)


# ── Windows: 보조 키를 뗄 때까지 기다렸다가 Ctrl+C ──────────
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C


def modifiers_down() -> bool:
    if sys.platform != "win32":
        return False
    state = ctypes.windll.user32.GetAsyncKeyState
    return any(state(vk) & 0x8000 for vk in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN))


def clipboard_sequence() -> int:
    return int(ctypes.windll.user32.GetClipboardSequenceNumber()) if sys.platform == "win32" else 0


def send_copy() -> None:
    k = ctypes.windll.user32.keybd_event
    k(VK_CONTROL, 0, 0, 0)
    k(0x43, 0, 0, 0)            # C
    k(0x43, 0, 2, 0)
    k(VK_CONTROL, 0, 2, 0)


def copy_selection(window_ok: Callable[[], bool], wait_release: float = 1.5, wait_copy: float = 0.6,
                   mods_down: Callable[[], bool] = modifiers_down, seq: Callable[[], int] = clipboard_sequence,
                   press: Callable[[], None] = send_copy, sleep: Callable[[float], None] = time.sleep) -> str:
    """보고 있던 창에서 선택한 글을 복사한다. → "copied" / "unchanged"(선택이 없었음 → 원래 클립보드 사용) /
    "skipped"(터미널 등이라 누르지 않음) / "busy"(단축키를 계속 누르고 있음)."""
    if not window_ok():
        return "skipped"
    end = time.monotonic() + wait_release
    while mods_down():                 # Ctrl+Alt를 누른 채로 C를 보내면 Ctrl+Alt+C가 되므로
        if time.monotonic() >= end:
            return "busy"
        sleep(0.03)
    before = seq()
    press()
    end = time.monotonic() + wait_copy
    while time.monotonic() < end:
        if seq() != before:
            sleep(0.05)               # 복사가 끝날 때까지 조금 더
            return "copied"
        sleep(0.03)
    return "unchanged"
