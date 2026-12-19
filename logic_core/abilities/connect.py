"""suggest_connection: 부탁을 하려면 외부 서비스(GitHub·Notion·다른 폴더)가 필요한데 연결이 없을 때.

Claude가 이 도구를 부르면 앱은 대답이 끝난 뒤 "GitHub에 연결할까요?"를 묻고, 연결 창을 띄운다.
연결되면 원래 부탁을 이어서 처리한다. 도구 자체는 아무것도 바꾸지 않아서 허락 없이 실행된다.
"""

from __future__ import annotations

from typing import Callable

from logic_core.mcp_presets import PRESETS, describe_for_tool, find, folder_allowed
from logic_core.tools import Tool

TOOL_NAME = "suggest_connection"


def make_suggest_connection_tool(offer: Callable[[str, str, bool], None],
                                 configured_name: Callable[[str], str | None],
                                 allowed_folders: Callable[[], list[str]] = lambda: []) -> Tool:
    """offer(preset_id, reason, resume): 앱에 연결 제안을 맡김 (작업자 스레드에서 불림).
    resume: 연결되면 지금 부탁을 이어서 처리할지 (주인이 '연결만 해줘'라고 했으면 False).
    configured_name(preset_id): 이미 등록된 서버 이름 (없으면 None)."""

    def run(args: dict) -> str:
        preset = find(str(args.get("service", "")))
        if preset is None:
            return "모르는 서비스예요. 고를 수 있는 것: " + ", ".join(p.id for p in PRESETS)
        existing = configured_name(preset.id)
        resume = args.get("resume", True) is not False
        if existing and preset.id == "folder":     # 폴더 연결은 있는데 그 폴더가 허용 목록에 없을 때: 폴더만 더함
            allowed = allowed_folders()
            match = folder_allowed(str(args.get("folder", "")), allowed)
            if match:       # 방금 더했는데 지난 대화만 보고 또 부른 경우: 다시 묻지 않음
                return (f"'{match}' 폴더는 이미 허용돼 있어요 (방금 더해졌을 수 있어요). 지난 대화의 '허용되지 않음'은 "
                        "이제 맞지 않아요. 연결을 제안하지 말고 바로 파일 도구로 부탁을 이어서 하세요. "
                        "지금 허용된 폴더: " + ", ".join(allowed))
            offer(preset.id, str(args.get("reason", ""))[:200], resume)
            return ("폴더 연결은 이미 있지만 그 폴더는 아직 허용되지 않았어요. 주인에게 폴더를 더할지 바로 물어볼게요. "
                    "대답에서는 '그 폴더도 볼 수 있게 추가하면 확인할 수 있어요'라고만 짧게 말하세요. "
                    "창이나 설정 방법 이야기는 하지 마세요.")
        if existing:
            return (f"{preset.title}은(는) 이미 '{existing}' 서버로 등록돼 있어요. 도구가 안 보이면 연결이 끊긴 것이니 "
                    "설정 'MCP' 탭에서 '다시 연결'을 눌러 보라고 안내하세요.")
        offer(preset.id, str(args.get("reason", ""))[:200], resume)
        then = "연결되면 지금 부탁을 이어서 처리해요. " if resume else ""
        return (f"앱이 대답 바로 뒤에 주인에게 {preset.title} 연결을 물어봐요. {then}"
                f"대답에서는 '{preset.title}에 연결하면 할 수 있어요'처럼 한 문장으로만 말하세요. "
                "창을 띄운다·여쭤본다 같은 과정 이야기나 설치·설정 방법은 말하지 마세요.")

    return Tool(
        name=TOOL_NAME,
        description=("주인의 부탁을 하려면 아래 외부 서비스에 접근해야 하는데 그 서비스의 도구(mcp_로 시작)가 없을 때 부른다. "
                     "주인이 그 서비스를 '연결해줘'라고 할 때도 부른다. 이미 그 서비스의 mcp_ 도구가 있으면 부르지 말고 그 도구를 쓴다. "
                     "단, folder는 예외: 파일 도구가 있어도 주인이 말한 폴더가 허용된 폴더(list_allowed_directories) 밖이면 "
                     "그 폴더를 열어 보려 하지 말고 바로 service=folder로 부르고, folder에 그 폴더를 적는다. "
                     "지난 대화에서 허용되지 않았던 폴더라도 그 뒤에 더해졌을 수 있으니 folder를 꼭 적는다. "
                     "단순히 그 서비스에 대해 묻는 질문('GitHub가 뭐야?')에는 부르지 않는다. 서비스: " + describe_for_tool()),
        input_schema={
            "type": "object",
            "properties": {
                "service": {"type": "string", "enum": [p.id for p in PRESETS]},
                "reason": {"type": "string", "description": "무엇을 하려고 필요한지 한 줄 (예: 'GitHub 이슈 목록을 보려고')"},
                "folder": {"type": "string",
                           "description": "service=folder일 때 보려는 폴더의 경로나 이름 (예: 'C:\\Users\\...\\Downloads', '다운로드')"},
                "resume": {"type": "boolean",
                           "description": "연결되면 지금 부탁을 이어서 할지. 주인이 연결만 해 달라고 했으면 false (기본 true)"},
            },
            "required": ["service"],
        },
        func=run,
        permission="free",
    )
