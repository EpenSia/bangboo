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
