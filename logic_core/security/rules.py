"""위험도 판단 규칙 (코드가 판단, LLM은 설명만).

점수를 더해서 등급을 정한다. 이유는 사람이 읽을 수 있는 한국어 문장으로 함께 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from logic_core.security.probes import Signature, WebOrigin

# 실행되거나 실행을 부를 수 있는 형식
EXECUTABLE_EXTS = {".exe", ".scr", ".com", ".pif", ".msi", ".dll", ".cpl", ".sys"}
SCRIPT_EXTS = {".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta"}
SHORTCUT_EXTS = {".lnk", ".url"}
CANDIDATE_EXTS = EXECUTABLE_EXTS | SCRIPT_EXTS | SHORTCUT_EXTS
# 문서처럼 보이게 속일 때 앞에 붙는 확장자
DECOY_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".hwp", ".txt",
              ".jpg", ".jpeg", ".png", ".gif", ".mp4", ".mp3", ".zip"}

LEVEL_HIGH = 6
LEVEL_MEDIUM = 3


@dataclass
class FileFacts:
    path: Path
    origin: WebOrigin | None = None
    signature: Signature | None = None
    hidden: bool = False
    in_risky_place: bool = False    # AppData, Temp, 시작프로그램 등
    is_autorun: bool = False        # 자동 실행으로 등록됨
    autorun_kind: str | None = None # 자동 실행 항목 / 예약 작업 / 서비스
    running: bool = False           # 지금 실행 중
    cpu_percent: float | None = None   # 주인이 쉬는 동안 계속 쓴 CPU (%)
    gpu_percent: float | None = None   # 주인이 쉬는 동안 계속 쓴 GPU (%)
    ioc: str | None = None             # 알려진 악성 목록과 일치한 내용 (해시·IP·도메인)
    network: str | None = None         # 연결된 인터넷 주소 (예: 203.0.113.5:443)
    chain_score: int = 0               # '무엇이 실행했나' 규칙 점수 (behavior.chain_risk)
    chain_reasons: list[str] = field(default_factory=list)


@dataclass
class Assessment:
    score: int
    level: str                      # high / medium / low
    reasons: list[str] = field(default_factory=list)
    kind: str = "파일"              # 실행 파일 / 스크립트 / 바로가기 / 자동 실행 항목


def file_kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in EXECUTABLE_EXTS:
        return "실행 파일"
    if ext in SCRIPT_EXTS:
        return "스크립트"
    if ext in SHORTCUT_EXTS:
        return "바로가기"
    return "파일"


def is_candidate(path: Path) -> bool:
    return path.suffix.lower() in CANDIDATE_EXTS


def double_extension(path: Path) -> str | None:
    """'보고서.pdf.exe' → '.pdf'. 아니면 None."""
    suffixes = [s.lower() for s in path.suffixes]
    if len(suffixes) >= 2 and suffixes[-1] in CANDIDATE_EXTS and suffixes[-2] in DECOY_EXTS:
        return suffixes[-2]
    return None


def assess(f: FileFacts) -> Assessment:
    score, reasons = 0, []
    if f.is_autorun:
        kind = f.autorun_kind or "자동 실행 항목"
    elif f.running:
        kind = "실행 중인 프로그램"
    else:
        kind = file_kind(f.path)
    ext = f.path.suffix.lower()

    if ext in SCRIPT_EXTS:
        score += 2
        reasons.append("명령을 바로 실행할 수 있는 스크립트 파일이에요")
    elif ext in EXECUTABLE_EXTS:
        score += 1

    decoy = double_extension(f.path)
    if decoy:
        score += 4
        reasons.append(f"'{decoy}' 문서처럼 보이게 이름을 꾸민 {ext} 파일이에요 (이중 확장자)")

    if f.origin and f.origin.zone >= 3:
        score += 1
        where = f" ({f.origin.host_url})" if f.origin.host_url else ""
        reasons.append(f"인터넷에서 받은 파일이에요{where}")

    sig = f.signature
    if sig is not None and ext not in SHORTCUT_EXTS:
        if sig.status == "Valid":
            score -= 2
            who = f": {sig.signer}" if sig.signer else ""
            reasons.append(f"정상적인 디지털 서명이 있어요{who}")
        elif sig.status == "NotSigned":
            score += 2
            reasons.append("디지털 서명이 없어요 (누가 만들었는지 확인할 수 없음)")
        elif sig.status == "HashMismatch":
            score += 4
            reasons.append("서명이 있지만 파일이 변조됐어요")
        else:
            score += 2
            reasons.append(f"디지털 서명을 신뢰할 수 없어요 ({sig.status})")

    if f.hidden:
        score += 1
        reasons.append("숨김 파일이에요")

    if f.in_risky_place:
        score += 2
        reasons.append("악성코드가 자주 숨는 위치(AppData·Temp 등)에 있어요")

    if f.is_autorun:
        score += 3
        how = {"예약 작업": "예약 작업으로", "서비스": "서비스로"}.get(f.autorun_kind or "", "")
        reasons.append(f"{how + ' ' if how else ''}자동으로 실행되게 등록됐어요")

    if f.running:
        score += 1
        reasons.append("지금 실행 중이에요")

    if f.cpu_percent is not None:
        score += 3
        reasons.append(f"주인이 PC를 쉬는 동안 CPU를 평균 {f.cpu_percent:.0f}%나 쓰고 있어요 "
                       "(몰래 코인을 캐는 채굴 프로그램의 대표적인 특징)")

    if f.gpu_percent is not None:
        score += 3
        reasons.append(f"주인이 PC를 쉬는 동안 그래픽카드(GPU)를 평균 {f.gpu_percent:.0f}%나 쓰고 있어요 "
                       "(그래픽카드로 코인을 캐는 채굴 프로그램의 대표적인 특징)")

    if f.chain_score:
        score += f.chain_score
        reasons = f.chain_reasons + reasons          # 가장 중요한 이유를 맨 앞에

    if f.network:
        score += 1
        reasons.append(f"인터넷에 연결돼 있어요 ({f.network})")

    if f.ioc:
        score += 10
        reasons.insert(0, f"알려진 악성 목록(IoC)과 일치해요: {f.ioc}")

    level = "high" if score >= LEVEL_HIGH else "medium" if score >= LEVEL_MEDIUM else "low"
    return Assessment(score=score, level=level, reasons=reasons, kind=kind)


RISKY_PARTS = ("\\appdata\\", "\\temp\\", "\\programdata\\", "\\start menu\\programs\\startup\\")


def in_risky_place(path: Path) -> bool:
    text = "\\" + str(path).lower().replace("/", "\\") + "\\"
    return any(part in text for part in RISKY_PARTS)


def command_target(command: str) -> Path | None:
    """자동 실행 명령에서 실행 파일 경로를 꺼낸다.
    '"C:\\App\\a.exe" --tray' → C:\\App\\a.exe,  'C:\\App\\a.exe -m' → C:\\App\\a.exe"""
    command = command.strip()
    if not command:
        return None
    if command.startswith('"'):
        end = command.find('"', 1)
        return Path(command[1:end]) if end > 1 else None
    low = command.lower()
    for ext in sorted(CANDIDATE_EXTS, key=len, reverse=True):
        i = low.find(ext + " ")
        if i == -1 and low.endswith(ext):
            i = len(low) - len(ext)
        if i != -1:
            return Path(command[: i + len(ext)])
    return Path(command.split()[0])
