"""행동 기반 보안 규칙: '무엇이 무엇을 실행했나', 알려진 악성 정보(IoC), 인터넷 연결.

파일 하나만 보면 정상처럼 보여도, '누가 실행했는지'가 수상하면 위험할 수 있다.
- 문서 프로그램(워드·엑셀·한글·PDF)이 PowerShell·cmd 같은 명령 도구를 실행 → 악성 매크로·문서의 전형
- 게임 런처가 명령 도구나, 자기 폴더 밖의 서명 없는 프로그램을 실행 → 런처·업데이트 서버가 뚫린
  공급망 공격(예: 게임 런처 업데이트로 악성코드가 퍼진 사건)의 전형

IoC(Indicator of Compromise): 보안 업체·기관이 공개하는 악성 파일 해시, 악성 서버 IP·도메인 목록.
data/ioc 폴더에 텍스트 파일로 넣어 두면 대조한다 (한 줄에 하나, # 뒤는 설명).
"""

from __future__ import annotations

import ipaddress
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from logic_core.security.probes import ProcInfo
from logic_core.security.rules import in_risky_place

# 프로그램 이름은 소문자, .exe 없이
OFFICE_APPS = {
    "winword": "워드", "excel": "엑셀", "powerpnt": "파워포인트", "outlook": "아웃룩", "msaccess": "액세스",
    "mspub": "퍼블리셔", "onenote": "원노트", "visio": "비지오",
    "hwp": "한글", "hword": "한컴 워드", "hcell": "한셀", "hshow": "한쇼",
    "acrord32": "아크로뱃 리더", "acrobat": "아크로뱃", "foxitpdfreader": "폭싯 PDF", "foxitreader": "폭싯 PDF",
}
LAUNCHERS = {
    "steam": "스팀", "steamwebhelper": "스팀", "epicgameslauncher": "에픽게임즈", "hoyoplay": "호요플레이",
    "battle.net": "배틀넷", "riotclientservices": "라이엇", "riotclientux": "라이엇",
    "ubisoftconnect": "유비소프트", "upc": "유비소프트", "eadesktop": "EA 앱", "galaxyclient": "GOG",
    "purple": "퍼플", "stove": "스토브", "stovelauncher": "스토브", "nexonplug": "넥슨", "ngm": "넥슨",
    "kakaogameslauncher": "카카오게임즈", "smilegatelauncher": "스마일게이트",
}
# 정상 프로그램이지만 공격자가 즐겨 쓰는 명령 도구 (Living-off-the-land)
TOOLS = {
    "powershell": "PowerShell", "pwsh": "PowerShell", "cmd": "명령 프롬프트", "wscript": "Windows 스크립트",
    "cscript": "Windows 스크립트", "mshta": "HTML 앱 실행기(mshta)", "rundll32": "rundll32", "regsvr32": "regsvr32",
    "certutil": "certutil", "bitsadmin": "bitsadmin", "wmic": "wmic", "schtasks": "예약 작업 도구", "curl": "curl",
}
# 명령에 이런 게 있으면 더 수상함 (숨겨서 실행, 인코딩된 명령, 내려받기)
SUSPICIOUS_ARGS = re.compile(
    r"(-enc\b|-encodedcommand|-e\s+[A-Za-z0-9+/=]{40,}|-w(indowstyle)?\s+hidden|frombase64string|downloadstring|"
    r"downloadfile|invoke-webrequest|\biwr\b|\birm\b|invoke-expression|\biex\b|urlcache|http[s]?://)",
    re.IGNORECASE,
)


def _base(name: str) -> str:
    n = name.lower()
    return n[:-4] if n.endswith(".exe") else n


@dataclass(frozen=True)
class ChainRisk:
    score: int
    reasons: list[str]
    parent: str


def chain_risk(child: ProcInfo, parent: ProcInfo | None) -> ChainRisk | None:
    """'parent가 child를 실행했다'가 수상하면 점수와 이유. 아니면 None."""
    if parent is None:
        return None
    pname, cname = _base(parent.name), _base(child.name)
    tool = TOOLS.get(cname)
    args = child.command_line or ""
    shady_args = bool(tool and SUSPICIOUS_ARGS.search(args))
    arg_note = f" — 명령: {args[:120]}{'…' if len(args) > 120 else ''}" if shady_args else ""

    if pname in OFFICE_APPS and tool:
        return ChainRisk(7 + (2 if shady_args else 0), [
            f"문서 프로그램({OFFICE_APPS[pname]})이 {tool}을(를) 실행했어요. 악성 매크로·문서가 쓰는 대표적인 방법이에요{arg_note}"
        ], parent.name)

    if pname in LAUNCHERS:
        who = LAUNCHERS[pname]
        if tool:
            # 런처가 설치 스크립트로 cmd를 쓰는 경우가 가끔 있어서, 수상한 명령일 때 더 높게
            return ChainRisk(4 + (4 if shady_args else 0), [
                f"게임 런처({who})가 {tool}을(를) 실행했어요. 런처·업데이트가 뚫린 공격에서 보이는 모습이에요{arg_note}"
            ], parent.name)
        # 게임은 보통 다른 드라이브의 라이브러리 폴더에 있으므로 '폴더 밖'만으로는 알리지 않음.
        # AppData·Temp처럼 악성코드가 숨는 곳의 프로그램을 실행했을 때만 (서명·위치 점수는 파일 규칙이 따로 더함)
        if child.path and in_risky_place(Path(child.path)):
            return ChainRisk(2, [f"게임 런처({who})가 AppData·Temp 같은 곳의 프로그램을 실행했어요"], parent.name)
    return None


# ── IoC ─────────────────────────────────────────────────
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")


class IocStore:
    """data/ioc/*.txt 의 악성 해시(SHA-256)·IP·도메인. 파일이 바뀌면 자동으로 다시 읽는다.

    형식이 자유로워서 보안 업체가 공개한 목록을 그대로 넣어도 된다:
    한 줄의 첫 칸(쉼표·공백·탭 앞)만 보고, '#' 뒤는 설명, 'hxxp://evil[.]com/x' 같은 무력화 표기도 풀어서 읽음."""

    def __init__(self, folder: str | Path = "data/ioc"):
        self.folder = Path(folder)
        self.lock = threading.Lock()
        self._stamp: tuple = ()
        self.hashes: set[str] = set()
        self.ips: set[str] = set()
        self.domains: set[str] = set()

    @property
    def count(self) -> int:
        return len(self.hashes) + len(self.ips) + len(self.domains)

    def refresh(self) -> None:
        files = sorted(self.folder.glob("*.txt")) + sorted(self.folder.glob("*.csv")) if self.folder.is_dir() else []
        stamp = tuple((str(p), p.stat().st_mtime, p.stat().st_size) for p in files)
        with self.lock:
            if stamp == self._stamp:
                return
            hashes, ips, domains = set(), set(), set()
            for p in files:
                try:
                    text = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for line in text.splitlines():
                    kind, value = parse_ioc(line)
                    {"hash": hashes, "ip": ips, "domain": domains}.get(kind, set()).add(value)
            self.hashes, self.ips, self.domains, self._stamp = hashes, ips, domains, stamp

    def match_hash(self, sha: str | None) -> bool:
        return bool(sha) and sha.lower() in self.hashes

    def match_ip(self, ip: str) -> bool:
        return ip in self.ips

    def match_domain(self, name: str) -> str | None:
        """'a.b.evil.com' → 목록에 'evil.com'이 있으면 'evil.com'."""
        parts = name.lower().rstrip(".").split(".")
        for i in range(len(parts) - 1):
            cand = ".".join(parts[i:])
            if cand in self.domains:
                return cand
        return None


def parse_ioc(line: str) -> tuple[str | None, str]:
    line = line.split("#", 1)[0].strip()
    if not line:
        return None, ""
    token = re.split(r"[,\s;\t]+", line.strip().strip('"'), maxsplit=1)[0].strip('"').lower()
    token = token.replace("[.]", ".").replace("(.)", ".").replace("hxxp", "http")   # 무력화 표기 풀기
    token = re.sub(r"^[a-z]+://", "", token).split("/", 1)[0]                      # URL이면 호스트만
    if _SHA256.match(token):
        return "hash", token
    host = token.rsplit(":", 1)[0] if token.count(":") == 1 else token             # ip:port
    try:
        return "ip", str(ipaddress.ip_address(host.strip("[]")))
    except ValueError:
        pass
    if _DOMAIN.match(host):
        return "domain", host
    return None, ""


def is_public_ip(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or a.is_reserved)
