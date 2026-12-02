"""테스트·디버그용 명령어 해석.

/energy                 현재 에너지 보기
/energy charge full     에너지를 100%로
/energy charge 50%      에너지를 50%로 (지금보다 낮은 값도 그 값으로 맞춤)
"""

from __future__ import annotations

import re

ENERGY_USAGE = "사용법: /energy charge full  또는  /energy charge 50%  (0~100)"


def parse_energy_command(text: str) -> float | None:
    """'/energy charge ...'에서 목표 에너지 값을 꺼낸다. 형식이 틀리면 ValueError.

    '/energy'만 입력하면 None (현재 값 보기)."""
    parts = text.strip().split()
    if not parts or parts[0].lower() != "/energy":
        raise ValueError(ENERGY_USAGE)
    if len(parts) == 1:
        return None
    if len(parts) != 3 or parts[1].lower() != "charge":
        raise ValueError(ENERGY_USAGE)

    value = parts[2].lower()
    if value in ("full", "max"):
        return 100.0
    match = re.fullmatch(r"(\d+(?:\.\d+)?)%?", value)
    if not match:
        raise ValueError(ENERGY_USAGE)
    level = float(match.group(1))
    if not 0 <= level <= 100:
        raise ValueError("에너지는 0~100% 사이로 넣어 주세요.")
    return level


# ── 화면(터미널·상주 앱)과 상관없이 쓰는 공통 명령 ─────────
# /quit, /debug처럼 화면마다 동작이 다른 명령은 각 화면에서 먼저 처리하고,
# 나머지 '/'로 시작하는 말은 전부 여기로 보낸다. (LLM으로는 절대 보내지 않음)

COMMON_HELP = [
    ("/help", "도움말"),
    ("/state", "방부 상태 보기"),
    ("/memory", "방부가 기억하는 것 보기 (상주 앱에서는 설정 창 '기억' 탭이 열려요)"),
    ("/tools", "방부가 할 수 있는 일 보기"),
    ("/energy", "에너지 보기 (테스트용 충전: /energy charge full, /energy charge 50%)"),
    ("/reminders", "등록된 알림 보기 (지우기: /reminders cancel r1)"),
]


def help_text(extra: list[tuple[str, str]] | None = None) -> str:
    rows = COMMON_HELP + (extra or [])
    return "명령어\n" + "\n".join(f"  {cmd:<8} {desc}" for cmd, desc in rows)


def is_command(text: str) -> bool:
    return text.strip().startswith("/")


def handle_command(core, text: str, extra_help: list[tuple[str, str]] | None = None) -> str:
    """공통 명령을 처리하고, 화면에 보여 줄 글을 돌려준다.

    core는 LogicCore (순환 import를 피하려고 타입 표시는 생략)."""
    text = text.strip()
    cmd = text.split()[0].lower()

    if cmd == "/help":
        return help_text(extra_help)

    if cmd == "/state":
        core.state.tick()
        return core.state.to_prompt()

    if cmd == "/memory":
        lines = [core.memory.facts.to_prompt()]
        episodes = core.memory.episodes.episodes
        if episodes:
            lines.append("[기억하는 일]")
            lines += [f"- ({ep.created_at:%m-%d}, 중요도 {ep.importance}) {ep.text}" for ep in episodes]
        return "\n".join(lines)

    if cmd == "/tools":
        schemas = core.tools.schemas()
        if not schemas:
            return "아직 할 수 있는 일이 없어요."
        return "\n".join(
            f"- {s['name']} [{core.tools.get(s['name']).permission}] {s['description']}" for s in schemas
        )

    if cmd == "/energy":
        try:
            level = parse_energy_command(text)
        except ValueError as e:
            return str(e)
        if level is None:
            core.state.tick()
            return f"현재 에너지: {core.state.energy:.0f}%\n{core.state.to_prompt()}"
        core.state.set_energy(level)
        core.save()
        return f"에너지를 {level:g}%로 맞췄어요.\n{core.state.to_prompt()}"

    if cmd in ("/reminders", "/알림"):
        return reminders_command(core, text)

    # 오타 난 명령이 LLM으로 넘어가 API 비용을 쓰지 않도록 여기서 막음
    return f"'{text}'은(는) 모르는 명령이에요.\n\n{help_text(extra_help)}"


def reminders_command(core, text: str) -> str:
    """/reminders, /reminders cancel r1 — LLM을 거치지 않고 알림 도구를 바로 씀 (비용 없음)."""
    parts = text.split()
    if core.tools.get("list_reminders") is None:
        return "알림 기능이 꺼져 있어요."
    if len(parts) == 1:
        return core.tools.get("list_reminders").func({})
    if len(parts) == 3 and parts[1].lower() in ("cancel", "삭제", "취소"):
        try:
            return core.tools.get("cancel_reminder").func({"id": parts[2]})
        except Exception as e:   # ToolError
            return str(e)
    return "사용법: /reminders  또는  /reminders cancel r1\n알림 등록은 말로 해 주세요. (예: '30분 뒤에 물 마시라고 알려줘')"
