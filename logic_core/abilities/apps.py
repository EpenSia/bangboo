"""앱 실행 능력: settings.json에 '등록된 앱'만 실행한다.

LLM은 앱 '이름'만 고를 수 있고, 실제 경로는 설정 파일에서만 온다.
→ LLM이 임의의 경로나 명령을 실행할 수 없다.

권한: notify (실행 전에 주인에게 알림)
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable

from logic_core.tools import Tool, ToolError

Launcher = Callable[[str], None]


def default_launcher(path: str) -> None:
    if hasattr(os, "startfile"):      # Windows: 바로가기(.lnk), URL(steam:// 등)도 실행 가능
        os.startfile(path)
    else:                             # 그 외 OS (개발·테스트용)
        subprocess.Popen([path])


def _normalize(name: str) -> str:
    return "".join(name.lower().split())


class AppLauncher:
    def __init__(self, apps: dict, launcher: Launcher = default_launcher):
        # 경로가 비어 있는 앱은 등록하지 않음 (예시 설정을 그대로 둔 경우)
        self.apps = {name: info for name, info in apps.items() if (info.get("path") or "").strip()}
        self.launcher = launcher

    def resolve(self, name: str) -> str | None:
        """이름이나 별칭으로 등록된 앱을 찾는다. 대소문자·띄어쓰기는 무시."""
        key = _normalize(name)
        for app_name, info in self.apps.items():
            candidates = [app_name, *info.get("aliases", [])]
            if any(_normalize(c) == key for c in candidates):
                return app_name
        return None

    def launch(self, args: dict) -> str:
        requested = str(args.get("app", ""))
        app_name = self.resolve(requested)
        if app_name is None:
            available = ", ".join(self.apps) or "없음"
            raise ToolError(f"'{requested}'은(는) 등록된 앱이 아니에요. 등록된 앱: {available}")

        path = self.apps[app_name]["path"]
        # 절대 경로인데 파일이 없으면 미리 알려 줌 (notepad.exe나 URL은 검사하지 않음)
        if Path(path).is_absolute() and not Path(path).exists():
            raise ToolError(f"'{app_name}' 경로에 파일이 없어요. 설정을 확인해 주세요: {path}")

        self.launcher(path)
        return f"'{app_name}'을(를) 실행했어요."

    def describe(self) -> str:
        lines = []
        for name, info in self.apps.items():
            aliases = info.get("aliases", [])
            lines.append(f"{name} (별칭: {', '.join(aliases)})" if aliases else name)
        return "; ".join(lines)


def make_launch_tool(apps: dict, launcher: Launcher = default_launcher) -> Tool | None:
    al = AppLauncher(apps, launcher)
    if not al.apps:
        return None
    return Tool(
        name="launch_app",
        description=(
            "주인 PC에 등록된 앱을 실행한다. 등록된 앱만 실행할 수 있다. "
            f"등록된 앱: {al.describe()}"
        ),
        input_schema={
            "type": "object",
            "properties": {"app": {"type": "string", "enum": list(al.apps), "description": "실행할 앱 이름"}},
            "required": ["app"],
        },
        func=al.launch,
        permission="notify",
        describe_action=lambda args: f"'{al.resolve(str(args.get('app', ''))) or args.get('app')}'을(를) 실행할게요.",
    )


# ── 앱 등록 (설정 창 '앱' 탭) ──────────────────────────────
MAX_APP_NAME_LEN = 20
LAUNCHABLE_EXTS = {".exe", ".lnk", ".url"}
# 스크립트는 실행 내용을 바꿔치기 당하기 쉬워서 등록하지 않는다 (보안)
BLOCKED_EXTS = {".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".hta", ".scr", ".msi"}
STORE_APP_PREFIX = "shell:AppsFolder\\"


def parse_aliases(text: str) -> list[str]:
    """'젠레스 존 제로, ZZZ ,  ' → ['젠레스 존 제로', 'ZZZ'] (중복 제거, 순서 유지)"""
    seen, result = set(), []
    for alias in text.split(","):
        alias = alias.strip()
        if alias and _normalize(alias) not in seen:
            seen.add(_normalize(alias))
            result.append(alias)
    return result


def validate_app_entry(name: str, path: str, aliases: list[str], apps: dict, editing: str | None = None) -> str | None:
    """앱 등록 내용을 검사한다. 문제가 있으면 이유를, 괜찮으면 None.

    editing: 수정 중인 앱의 원래 이름 (자기 자신과는 중복 검사를 하지 않음)"""
    name, path = name.strip(), path.strip()
    if not name:
        return "앱 이름을 넣어 주세요."
    if len(name) > MAX_APP_NAME_LEN:
        return f"앱 이름은 {MAX_APP_NAME_LEN}글자까지 넣을 수 있어요."
    if not path:
        return "실행할 파일 경로를 넣어 주세요."

    # 이름·별칭이 다른 앱과 겹치면 "젠존제 켜줘"가 어느 앱인지 모호해짐
    taken = {}
    for other, info in apps.items():
        if other == editing:
            continue
        for word in [other, *info.get("aliases", [])]:
            taken[_normalize(word)] = other
    for word in [name, *aliases]:
        if _normalize(word) in taken:
            return f"'{word}'은(는) 이미 '{taken[_normalize(word)]}' 앱에서 쓰고 있어요."

    if path.startswith(STORE_APP_PREFIX) or "://" in path:
        return None   # Store 앱(shell:AppsFolder\…)이나 steam:// 같은 주소
    suffix = Path(path).suffix.lower()
    if suffix in BLOCKED_EXTS:
        return f"보안을 위해 {suffix} 파일은 등록할 수 없어요. 실행 파일(.exe)이나 바로가기(.lnk)를 골라 주세요."
    if suffix not in LAUNCHABLE_EXTS:
        return "실행 파일(.exe), 바로가기(.lnk, .url), Store 앱만 등록할 수 있어요."
    if Path(path).is_absolute() and not Path(path).exists():
        return "그 경로에 파일이 없어요. 경로를 확인해 주세요."
    return None


def list_start_menu_apps(runner: Callable[[list[str]], str] | None = None) -> list[tuple[str, str]]:
    """시작 메뉴에 있는 앱 목록 [(이름, 실행 경로)]. Windows 전용 (Get-StartApps).

    Store 앱도 'shell:AppsFolder\\앱ID'로 실행할 수 있어서, 설치 폴더를 몰라도 등록할 수 있다."""
    import json

    command = [
        "powershell", "-NoProfile", "-NonInteractive", "-Command",
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress",
    ]
    if runner is None:
        def runner(cmd: list[str]) -> str:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # 검은 창이 깜빡이지 않게
            done = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=20, creationflags=flags)
            return done.stdout.decode("utf-8", errors="replace")

    try:
        output = runner(command).strip()
    except (OSError, subprocess.SubprocessError) as e:
        raise ToolError(f"시작 메뉴 앱 목록을 가져오지 못했어요 ({e})") from e
    if not output:
        return []
    data = json.loads(output)
    if isinstance(data, dict):   # 앱이 하나면 리스트가 아니라 객체로 옴
        data = [data]
    apps = [(str(d.get("Name", "")).strip(), STORE_APP_PREFIX + str(d.get("AppID", "")).strip())
            for d in data if d.get("Name") and d.get("AppID")]
    return sorted(apps, key=lambda a: a[0].lower())
