"""방부 능력(도구) 기본 구조.

모든 도구에는 권한 등급이 있다.
- free    : 읽기만 하는 것 (날씨, 문서 검색) → 바로 실행
- notify  : 되돌리기 쉬운 것 (등록된 앱 실행) → 주인에게 알리고 실행
- approve : 되돌리기 어려운 것 (파일 격리·삭제, 외부 전송) → 주인이 허락해야 실행

도구 함수는 dict를 받아 str 또는 dict를 돌려준다.
실패는 ToolError로 알리고, 그 외 예외도 여기서 잡아서 방부가 멈추지 않게 한다.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

Permission = Literal["free", "notify", "approve"]


class ToolError(Exception):
    """도구가 일을 못 했을 때. 메시지는 LLM에게 그대로 전달된다."""


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    func: Callable[[dict], Any]
    permission: Permission = "free"
    # notify/approve일 때 주인에게 보여 줄 문장 (예: "'메모장'을 실행할게요.")
    describe_action: Callable[[dict], str] | None = None
    # approve 도구라도 이번 인자로는 허락이 필요 없을 때 False (예: 지울 기억이 하나도 없을 때)
    needs_approval: Callable[[dict], bool] | None = None

    def action_text(self, args: dict) -> str:
        if self.describe_action:
            return self.describe_action(args)
        return f"{self.name} 도구를 실행할게요. ({format_args(args)})"


def format_args(args: dict, limit: int = 300) -> str:
    """허락 창에 보여 줄 인자: JSON 그대로 쓰면 경로가 'E:\\\\Work'처럼 보여서, '이름: 값'으로 읽기 쉽게."""
    parts = []
    for key, value in (args or {}).items():
        shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        parts.append(f"{key}: {shown}")
    text = ", ".join(parts) or "(없음)"
    return text if len(text) <= limit else text[:limit] + "…"


@dataclass
class ToolOutput:
    """글과 함께 그림도 돌려주는 도구용 (예: 화면 찍기). images: [{"media_type": "image/jpeg", "data": base64}]"""
    text: str
    images: list[dict] = field(default_factory=list)


@dataclass
class ToolResult:
    content: str
    is_error: bool = False
    images: list[dict] = field(default_factory=list)   # Claude에게 같이 보낼 그림 (기억에는 남기지 않음)


class ToolRegistry:
    """도구 목록. MCP 서버처럼 배경 스레드가 도구를 넣고 빼는 동안 대화 스레드가 읽을 수 있어서 잠금을 건다."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._lock = threading.RLock()

    def register(self, tool: Tool | None) -> None:
        if tool is None:          # 설정이 없어 만들어지지 않은 도구는 건너뜀
            return
        with self._lock:
            if tool.name in self._tools:
                raise ValueError(f"이미 등록된 도구: {tool.name}")
            self._tools[tool.name] = tool

    def unregister(self, name: str) -> None:
        """도구를 뺀다 (설정 창에서 앱 목록을 바꿨을 때 앱 실행 도구를 새로 만들기 위해)."""
        with self._lock:
            self._tools.pop(name, None)

    def replace(self, name: str, tool: Tool | None) -> None:
        """같은 이름의 도구를 새 것으로 바꾼다. tool이 None이면 빼기만 한다."""
        with self._lock:
            self.unregister(name)
            self.register(tool)

    def get(self, name: str) -> Tool | None:
        with self._lock:
            return self._tools.get(name)

    def names(self) -> list[str]:
        with self._lock:
            return list(self._tools)

    def schemas(self) -> list[dict]:
        """LLM API에 넘길 도구 목록."""
        with self._lock:
            tools = list(self._tools.values())
        return [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]

    def needs_approval(self, name: str, args: dict) -> str | None:
        """이 호출이 허락을 받아야 하면 주인에게 보여 줄 문장, 아니면 None."""
        tool = self.get(name)
        if tool is None or tool.permission != "approve":
            return None
        if tool.needs_approval is not None and not tool.needs_approval(args):
            return None
        return tool.action_text(args)

    def execute(
        self,
        name: str,
        args: dict,
        approver: Callable[[str], bool],
        notifier: Callable[[str], None],
    ) -> ToolResult:
        tool = self.get(name)
        if tool is None:
            return ToolResult(f"없는 도구예요: {name}", is_error=True)

        if tool.permission == "approve" and (tool.needs_approval is None or tool.needs_approval(args)):
            if not approver(tool.action_text(args)):
                return ToolResult("주인이 허락하지 않아서 실행하지 않았어요.")
        elif tool.permission == "notify":
            text = tool.action_text(args)
            if text:                      # 빈 글이면 알리지 않음 (예: 집중 모드 '상태 보기'처럼 읽기만 할 때)
                notifier(text)

        try:
            result = tool.func(args)
        except ToolError as e:
            return ToolResult(str(e), is_error=True)
        except Exception as e:  # 예상 못 한 오류도 방부를 멈추게 하지 않음
            return ToolResult(f"도구 실행 중 오류가 났어요 ({type(e).__name__}: {e})", is_error=True)

        if isinstance(result, ToolOutput):
            return ToolResult(result.text, images=list(result.images))
        if isinstance(result, str):
            return ToolResult(result)
        return ToolResult(json.dumps(result, ensure_ascii=False))
