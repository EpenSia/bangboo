"""보안 감시를 방부와 연결: 먼저 알리는 트리거 + 대화에서 쓰는 도구.

- 알림 문장은 정해진 글 (크레딧 없음).
- 주인이 "보안 확인해줘", "왜 위험해?"라고 물을 때만 LLM이 security_report 결과로 설명한다.
  LLM에는 경로·이유 같은 정보만 가고, 파일 내용은 가지 않는다.
- 격리·신뢰는 '승인 필수', Defender 검사는 '알림 후 실행'.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Callable

from logic_core.persona import with_subject_josa
from logic_core.security.defender import DefenderStatusCache
from logic_core.security.scanner import Finding, SecurityScanner
from logic_core.tools import Tool, ToolError
from logic_core.triggers import Notice

TAB_SECURITY = "보안"


def place_label(f: Finding) -> str:
    if f.source in ("autorun", "task", "service"):
        return {"task": "예약 작업 목록", "service": "서비스 목록"}.get(f.source, "자동 실행 목록")
    p = f.path.lower().replace("/", "\\")
    if "\\downloads\\" in p:
        return "다운로드 폴더"
    if "\\desktop\\" in p:
        return "바탕화면"
    return str(Path(f.path).parent)


def main_reason(f: Finding) -> str:
    """알림에 쓸 대표 이유 (좋은 이유 '서명이 있어요'는 빼고)."""
    risky = [r for r in f.reasons if "정상적인 디지털 서명" not in r and "등록 위치:" not in r]
    # 가장 결정적인 이유를 먼저: 악성 목록 일치 > 실행 관계 > 채굴(CPU·GPU) > 나머지
    def rank(r: str) -> int:
        if "IoC" in r:
            return 0
        if "실행했어요" in r:
            return 1
        if "CPU" in r or "GPU" in r:
            return 2
        return 3
    risky.sort(key=rank)
    return risky[0] if risky else "확인이 필요해요"


def notice_for(f: Finding) -> Notice:
    high = f.level == "high"
    where = place_label(f)
    if f.source == "ioc":
        head = f"주인님! '{f.name}'이(가) 알려진 악성 정보와 일치해요!"
    elif f.source == "chain":
        head = f"주인님! 수상한 방식으로 '{f.name}'이(가) 실행됐어요!"
    elif f.source == "network":
        head = f"주인님! 서명 없는 프로그램 '{f.name}'이(가) 인터넷에 연결돼 있어요!"
    elif f.source == "gpu":
        head = f"주인님! '{f.name}'이(가) 주인님이 쉬는 동안 그래픽카드를 계속 많이 쓰고 있어요!"
    elif f.source == "cpu":
        head = f"주인님! '{f.name}'이(가) 주인님이 쉬는 동안 CPU를 계속 많이 쓰고 있어요!"
    elif f.source == "process":
        head = f"주인님! 처음 보는 프로그램 '{f.name}'이(가) 실행됐어요!"
    elif f.source in ("autorun", "task", "service"):
        how = {"task": "예약 작업으로", "service": "서비스로"}.get(f.source, "컴퓨터를 켤 때마다 실행되게")
        head = f"주인님! 처음 보는 프로그램 '{f.name}'이(가) {how} 등록됐어요!"
    else:
        head = f"주인님! 처음 보는 {with_subject_josa(f.kind)} {where}에 생겼어요! ('{f.name}')"
    tail = " 해킹 파일일 수도 있으니 꼭 확인해 주세요!" if high else " 한번 확인해 주세요."
    return Notice(
        id=f"security:{f.id}",
        text=f"{head} {main_reason(f)}.{tail} ('보안 확인해줘'라고 하면 자세히 알려 드릴게요.)",
        emotion="angry" if high else "confused",
        priority="urgent" if high else "warn",
        action=f"open_settings:{TAB_SECURITY}",
    )


class SecurityTrigger:
    """새 발견(아직 조치 안 한 것)마다 한 번씩 알린다. (알림 관리자가 id로 중복을 막음)"""

    def __init__(self, scanner: SecurityScanner):
        self.scanner = scanner

    def check(self, now: datetime) -> list[Notice]:
        return [notice_for(f) for f in self.scanner.findings(include_closed=False)]


# ── 도구 ──────────────────────────────────────────────────
def _finding_or_error(scanner: SecurityScanner, finding_id: str) -> Finding:
    f = scanner.get(str(finding_id))
    if f is None:
        raise ToolError("그런 발견 기록이 없어요. 먼저 security_report로 목록을 확인하세요.")
    return f


def make_security_report_tool(scanner: SecurityScanner, defender: DefenderStatusCache | None = None) -> Tool:
    def run(_args: dict) -> dict:
        if not scanner.state.enabled:
            return {"감시": "꺼짐", "안내": "설정 창의 '보안' 탭에서 켤 수 있어요."}
        open_items = [f for f in scanner.findings() if f.status in ("new", "stopped")]
        status = defender.status if defender else None
        return {
            "감시": "켜짐",
            "Windows Defender": status.summary() if status else "확인하지 못함",
            "감시 폴더": scanner.state.folders,
            "자동 실행 감시": scanner.state.watch_autoruns,
            "확인이 필요한 발견": [
                {"id": f.id, "파일": f.name, "경로": f.path, "종류": f.kind, "위험도": f.level,
                 "발견 시각": f.found_at, "이유": f.reasons, "상태": f.status,
                 "실행 중(프로세스 번호)": f.pid} for f in open_items
            ],
            "격리된 파일 수": len(scanner.quarantined()),
            "알려진 악성 목록(IoC)": (f"{scanner.ioc.count}개 항목 (data\\ioc 폴더)" if scanner.ioc.count
                                    else "없음 — data\\ioc 폴더에 악성 해시·IP·도메인 목록(.txt)을 넣으면 대조해요"),
            "감시 항목": "새 파일·자동 실행·예약 작업·서비스·처음 보는 프로그램·채굴(CPU·GPU)·"
                       "문서 프로그램/런처가 명령 도구 실행·서명 없는 프로그램의 인터넷 연결·IoC",
            "주의": "방부의 감시는 백신을 대신하지 않는 보조 기능이에요.",
        }

    return Tool(
        name="security_report",
        description=(
            "보안 감시 결과를 본다: 새로 생긴 의심 파일·자동 실행 항목과 위험하다고 본 이유. "
            "주인이 '보안 확인해줘', '그 파일 왜 위험해?'라고 물을 때 쓴다. 이유를 쉬운 말로 설명하고, "
            "격리·신뢰·Defender 검사 중 무엇을 할 수 있는지 알려 준다. 위험하다고 단정하지 말고 '의심된다'고 말한다."
        ),
        input_schema={"type": "object", "properties": {}},
        func=run,
        permission="free",
    )


def make_quarantine_tool(scanner: SecurityScanner) -> Tool:
    def describe(args: dict) -> str:
        f = scanner.get(str(args.get("finding_id", "")))
        return f"'{f.name}'을(를) 격리할게요.\n위치: {f.path}\n(지우지 않고 실행 못 하게 옮겨 두며, 나중에 복원할 수 있어요)" \
            if f else "알 수 없는 파일을 격리하려고 해요."

    def run(args: dict) -> str:
        _finding_or_error(scanner, args.get("finding_id", ""))
        try:
            return scanner.quarantine(str(args["finding_id"]))
        except (ValueError, OSError) as e:
            raise ToolError(str(e)) from e

    return Tool(
        name="quarantine_file",
        description="의심 파일을 격리한다(실행 못 하게 옮기기, 복원 가능). 주인이 격리를 원할 때만 쓴다.",
        input_schema={"type": "object", "properties": {"finding_id": {"type": "string"}}, "required": ["finding_id"]},
        func=run, permission="approve", describe_action=describe,
    )


def make_terminate_tool(scanner: SecurityScanner) -> Tool:
    def describe(args: dict) -> str:
        f = scanner.get(str(args.get("finding_id", "")))
        return f"실행 중인 '{f.name}'(프로세스 {f.pid})을(를) 끌게요.\n위치: {f.path}" if f else "알 수 없는 프로그램을 끄려고 해요."

    def run(args: dict) -> str:
        _finding_or_error(scanner, args.get("finding_id", ""))
        try:
            return scanner.terminate(str(args["finding_id"]))
        except (ValueError, OSError) as e:
            raise ToolError(str(e)) from e

    return Tool(
        name="terminate_process",
        description="실행 중인 의심 프로그램(채굴 의심 등)을 끈다. 주인이 원할 때만. 끈 뒤에는 격리를 권한다.",
        input_schema={"type": "object", "properties": {"finding_id": {"type": "string"}}, "required": ["finding_id"]},
        func=run, permission="approve", describe_action=describe,
    )


def make_trust_tool(scanner: SecurityScanner) -> Tool:
    def describe(args: dict) -> str:
        f = scanner.get(str(args.get("finding_id", "")))
        return f"'{f.name}'을(를) 믿을 수 있는 파일로 기록할게요. 앞으로 이 파일은 알리지 않아요." \
            if f else "알 수 없는 파일을 신뢰 목록에 넣으려고 해요."

    def run(args: dict) -> str:
        _finding_or_error(scanner, args.get("finding_id", ""))
        return scanner.trust(str(args["finding_id"]))

    return Tool(
        name="trust_file",
        description="주인이 '내가 받은 거 맞아', '괜찮은 파일이야'라고 할 때 그 파일을 신뢰 목록에 넣는다.",
        input_schema={"type": "object", "properties": {"finding_id": {"type": "string"}}, "required": ["finding_id"]},
        func=run, permission="approve", describe_action=describe,
    )


def defender_path() -> Path:
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Windows Defender" / "MpCmdRun.exe"


Runner = Callable[[list[str]], int]


def run_defender_scan(path: Path, runner: Runner | None = None) -> str:
    exe = defender_path()
    if runner is None:
        if not exe.exists():
            raise ToolError("Windows Defender를 찾을 수 없어요.")

        def runner(cmd: list[str]) -> int:
            return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=300,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
    if not Path(path).exists():
        raise ToolError("파일이 이미 없어요.")
    try:
        code = runner([str(exe), "-Scan", "-ScanType", "3", "-File", str(path)])
    except (OSError, subprocess.SubprocessError) as e:
        raise ToolError(f"Defender 검사를 실행하지 못했어요 ({e})") from e
    if code == 0:
        return "Windows Defender 검사 결과: 알려진 위협은 발견되지 않았어요. (알려지지 않은 새 악성코드일 가능성까지 없다는 뜻은 아니에요)"
    if code == 2:
        return "Windows Defender가 위협을 발견했어요! Windows 보안 앱의 '보호 기록'을 확인해 주세요."
    return f"Defender 검사가 끝났지만 결과를 확인하지 못했어요 (코드 {code})."


def make_defender_tool(scanner: SecurityScanner, runner: Runner | None = None) -> Tool:
    def run(args: dict) -> str:
        f = _finding_or_error(scanner, args.get("finding_id", ""))
        return run_defender_scan(Path(f.path), runner)

    return Tool(
        name="defender_scan",
        description="의심 파일 하나를 Windows Defender로 검사한다. 몇 초~몇 분 걸린다.",
        input_schema={"type": "object", "properties": {"finding_id": {"type": "string"}}, "required": ["finding_id"]},
        func=run, permission="notify",
        describe_action=lambda a: "Windows Defender로 검사할게요. 잠시만요!",
    )


def register_security_tools(registry, scanner: SecurityScanner, defender: DefenderStatusCache | None = None) -> None:
    for tool in (make_security_report_tool(scanner, defender), make_quarantine_tool(scanner),
                 make_terminate_tool(scanner),
                 make_trust_tool(scanner), make_defender_tool(scanner)):
        registry.replace(tool.name, tool)
