"""자주 쓰는 MCP 연결을 '고를 것만 묻는' 방식으로 만드는 부분.

사용자가 MCP를 등록하고 싶어지는 순간은 보통 '방부가 그걸 못 해서 막혔을 때'다.
그래서 Claude가 suggest_connection 도구로 "GitHub에 연결하면 할 수 있어요"를 띄우고,
연결 창은 명령·인자 대신 폴더나 토큰처럼 사람이 아는 것만 묻는다.

넣은 서버는 각 회사·MCP 공식 저장소가 직접 관리하는 것만:
- 내 PC 폴더: @modelcontextprotocol/server-filesystem (MCP 공식 참조 서버, npx)
- GitHub: github/github-mcp-server (GitHub 공식, 실행 파일 또는 Docker)
- Notion: @notionhq/notion-mcp-server (Notion 공식, npx)
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from logic_core.mcp import McpServerConfig, clean_server_name


@dataclass(frozen=True)
class Secret:
    key: str              # 환경 변수 이름
    label: str            # 입력칸 이름
    help_url: str         # 만드는 곳
    hint: str             # 만드는 법: 그 사이트 화면의 항목 이름 그대로, 위에서 아래 순서로 (한 줄에 한 단계)


@dataclass(frozen=True)
class Runner:
    """서버를 실행하는 한 가지 방법. program이 PC에 있으면 쓸 수 있음."""
    program: str                      # npx / docker / github-mcp-server
    args: tuple[str, ...]             # {folder}는 고른 폴더로 바뀜
    readonly_args: tuple[str, ...] = ()   # '읽기만' 선택 시 덧붙일 인자 (program 뒤, 위치는 readonly_at)
    readonly_at: int = -1             # 끼워 넣을 자리 (-1 = 맨 뒤)
    label: str = ""


@dataclass(frozen=True)
class Preset:
    id: str
    title: str
    summary: str                      # 연결하면 방부가 할 수 있는 일
    examples: tuple[str, ...]         # 이렇게 부탁하면 돼요
    server_name: str
    runners: tuple[Runner, ...]       # 앞에 있을수록 먼저 씀
    install_help: str                 # 실행 방법이 하나도 없을 때 안내
    install_url: str
    install_command: str = ""         # 복사해서 바로 실행할 수 있는 설치 명령 (있으면)
    needs_folder: bool = False
    secret: Secret | None = None
    readonly_option: bool = False     # '읽기만 하기' 선택지를 보여 줄지
    pick_program: str = ""            # 실행 파일을 직접 고를 수 있으면 그 이름 (예: github-mcp-server.exe)
    signature: str = ""               # 실행 내용에 들어 있으면 같은 서버로 봄 (패키지·이미지 이름)
    keywords: tuple[str, ...] = field(default_factory=tuple)


NODE_HELP = ("Node.js가 필요해요 (npx가 함께 깔려요). 설치한 뒤 방부를 다시 켜고 '다시 확인'을 눌러 주세요.")

PRESETS: tuple[Preset, ...] = (
    Preset(
        id="folder", title="내 PC 폴더",
        summary="고른 폴더 안의 파일을 찾아보고 읽어요. 허락하면 파일을 새로 만들거나 고칠 수도 있어요.",
        examples=("다운로드 폴더에 뭐 있는지 봐줘", "이 폴더에서 작년 보고서 찾아줘"),
        server_name="filesystem",
        runners=(Runner("npx", ("-y", "@modelcontextprotocol/server-filesystem", "{folder}"), label="npx (Node.js)"),),
        install_help=NODE_HELP, install_url="https://nodejs.org/ko/download",
        install_command="winget install OpenJS.NodeJS.LTS",
        needs_folder=True, signature="server-filesystem",
        keywords=("폴더", "파일 목록", "folder", "filesystem"),
    ),
    Preset(
        id="github", title="GitHub",
        summary="내 저장소의 이슈·풀 리퀘스트·코드를 찾아보고 정리해요.",
        examples=("내 GitHub 이슈 정리해줘", "bangboo 저장소 최근 커밋 알려줘"),
        server_name="github",
        runners=(
            Runner("github-mcp-server", ("stdio",), readonly_args=("--read-only",), label="실행 파일"),
            Runner("docker", ("run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN",
                              "ghcr.io/github/github-mcp-server"),
                   readonly_args=("-e", "GITHUB_READ_ONLY=1"), readonly_at=3, label="Docker"),
        ),
        install_help=("GitHub 공식 MCP 서버 실행 파일이 필요해요. 릴리스 페이지에서 Windows용(…Windows_x86_64.zip)을 "
                      "받아 압축을 풀고 '실행 파일 고르기'로 github-mcp-server.exe를 골라 주세요. "
                      "Docker Desktop이 있으면 그걸로도 돼요."),
        install_url="https://github.com/github/github-mcp-server/releases",
        secret=Secret("GITHUB_PERSONAL_ACCESS_TOKEN", "GitHub 토큰",
                      "https://github.com/settings/personal-access-tokens/new",
                      "'토큰 만드는 곳 열기'를 누르면 GitHub의 'New fine-grained personal access token' 화면이 열려요. "
                      "위에서부터 이렇게 채워 주세요.\n"
                      "① Token name — 아무 이름 (예: bangboo)\n"
                      "② Resource owner — 내 계정 그대로 두기\n"
                      "③ Expiration — 쓸 기간 (기본 30일. 지나면 토큰을 새로 만들어 여기에 다시 넣어야 해요)\n"
                      "④ Repository access — 방부가 볼 저장소 범위\n"
                      "    · Public repositories: 공개 저장소만 읽기. 가장 안전하고, 공개 저장소면 이걸로 충분해요 → ⑤는 건너뛰기\n"
                      "    · Only select repositories: 비공개 저장소도 봐야 할 때. 아래 목록에서 볼 저장소를 골라요\n"
                      "⑤ Permissions — 'Only select repositories'를 골랐을 때만: 'Account' 칸이 아니라 'Repositories' 칸의 'Add permissions'를 눌러 "
                      "Contents(코드·파일), Issues(이슈), Pull requests(코드 변경 제안)를 추가하고, 각각 'Read-only'(읽기만)로 두기\n"
                      "⑥ 맨 아래 'Generate token' → 나온 'github_pat_…' 글자를 복사해 여기에 붙여 넣기 "
                      "(그 화면을 닫으면 다시 볼 수 없어요)"),
        readonly_option=True, pick_program="github-mcp-server.exe", signature="github-mcp-server",
        keywords=("github", "깃허브", "깃헙", "이슈", "풀 리퀘", "pr", "저장소", "레포"),
    ),
    Preset(
        id="notion", title="Notion",
        summary="Notion 페이지·데이터베이스를 찾아 읽고, 허락하면 페이지를 만들거나 고쳐요.",
        examples=("노션 회의록에서 지난주 결정 사항 찾아줘", "노션에 오늘 할 일 페이지 만들어줘"),
        server_name="notion",
        runners=(Runner("npx", ("-y", "@notionhq/notion-mcp-server"), label="npx (Node.js)"),),
        install_help=NODE_HELP, install_url="https://nodejs.org/ko/download",
        install_command="winget install OpenJS.NodeJS.LTS",
        secret=Secret("NOTION_TOKEN", "Notion 토큰 (ntn_…)", "https://www.notion.so/profile/integrations",
                      "'토큰 만드는 곳 열기'를 누르면 Notion의 통합(Integrations) 화면이 열려요.\n"
                      "① '새 통합 만들기'(New integration) — 이름(예: bangboo)을 넣고, 연결할 워크스페이스를 고르고, "
                      "유형은 '내부'(Internal)로 저장\n"
                      "② 만든 통합의 '내부 통합 시크릿'(Internal Integration Secret)에서 '표시' → 'ntn_…' 글자를 복사해 여기에 붙여 넣기\n"
                      "③ 노션에서 방부가 읽을 페이지를 열고 오른쪽 위 '…' → '연결'(Connections) → 방금 만든 통합 추가\n"
                      "    · 이렇게 연결한 페이지와 그 아래 페이지만 읽을 수 있어요. 다른 페이지는 보이지 않아요"),
        signature="notion-mcp-server",
        keywords=("notion", "노션"),
    ),
)


def find(preset_id: str) -> Preset | None:
    return next((p for p in PRESETS if p.id == preset_id), None)


def available_runner(preset: Preset, which: Callable[[str], str | None] = shutil.which) -> Runner | None:
    """PC에 있는 실행 방법 중 첫 번째."""
    return next((r for r in preset.runners if which(r.program)), None)


def picked_runner(preset: Preset, program_path: str) -> Runner:
    """사용자가 직접 고른 실행 파일(예: github-mcp-server.exe)로 첫 번째 방법을 실행."""
    base = preset.runners[0]
    return Runner(program_path, base.args, base.readonly_args, base.readonly_at, label="고른 실행 파일")


def configured(preset: Preset, servers: list[McpServerConfig]) -> McpServerConfig | None:
    """이미 등록된 같은 서버: 이름이 같거나, 실행 내용에 그 서버만의 이름(signature)이 들어 있으면."""
    for s in servers:
        text = " ".join([Path(s.command).name, *s.args]).lower()
        if s.name == preset.server_name or preset.signature in text:
            return s
    return None


def preset_for_config(cfg: McpServerConfig) -> Preset | None:
    """등록된 서버가 어느 '연결할 수 있는 프로그램'(프리셋)인지 (직접 추가한 낯선 서버면 None)."""
    for preset in PRESETS:
        if configured(preset, [cfg]) is not None:
            return preset
    return None


def same_path(a: str | Path, b: str | Path) -> bool:
    """Windows에서 대소문자·구분자·끝 슬래시가 달라도 같은 폴더인지."""
    norm = lambda p: os.path.normcase(os.path.normpath(str(p)))
    return norm(a) == norm(b)


def guess_folder(wanted: str, home: Path) -> Path:
    """폴더 고르기 창을 열 곳. 방부가 시도한 경로가 있으면 거기, 틀린 경로(C:\\Users\\Downloads 같은)면
    내 홈 아래 같은 이름 폴더, 그것도 없으면 홈."""
    if wanted:
        path = Path(wanted)
        try:
            if path.is_dir():
                return path
            if path.name and (home / path.name).is_dir():
                return home / path.name
        except OSError:
            pass
    return home


def missing_inputs(preset: Preset, runner: Runner | None, folder: str = "", secret: str = "",
                   has_saved_secret: bool = False) -> list[str]:
    """연결하기 전에 아직 채우지 않은 것 (사람이 읽는 말)."""
    out = []
    if runner is None:
        out.append("실행 준비물")
    if preset.needs_folder and not (folder and Path(folder).is_dir()):
        out.append("폴더")
    if preset.secret and not secret.strip() and not has_saved_secret:
        out.append(preset.secret.label)
    return out


def unique_name(base: str, taken: set[str]) -> str:
    name = clean_server_name(base)
    if name not in taken:
        return name
    i = 2
    while f"{name}-{i}" in taken:
        i += 1
    return f"{name}-{i}"


def build_config(preset: Preset, runner: Runner, folder: str = "", readonly: bool = False,
                 taken: set[str] | None = None) -> McpServerConfig:
    """고른 것들 → MCP 서버 설정. 권한은 언제나 '쓸 때마다 허락받기'로 시작."""
    args = [a.replace("{folder}", str(Path(folder))) if "{folder}" in a else a for a in runner.args]
    if readonly and preset.readonly_option and runner.readonly_args:
        at = len(args) if runner.readonly_at < 0 else runner.readonly_at
        args[at:at] = list(runner.readonly_args)
    return McpServerConfig(
        name=unique_name(preset.server_name, taken or set()),
        command=runner.program, args=args,
        env_keys=[preset.secret.key] if preset.secret else [],
        enabled=True, permission="approve",
        auto_readonly=True,       # 서버가 '읽기만'이라고 밝힌 도구는 알리고 실행 (설정에서 바꿀 수 있음)
    )


def describe_for_tool() -> str:
    """suggest_connection 도구 설명에 넣을 목록."""
    return "; ".join(f"{p.id}={p.title}({p.summary.split('.')[0]})" for p in PRESETS)


def ask_phrase(preset: Preset) -> str:
    """연결 제안 창에서 '무엇만 하면 되는지'."""
    if preset.needs_folder:
        return "폴더만 고르면 돼요."
    if preset.secret:
        return "토큰만 넣으면 돼요 (만드는 법도 안내해 드려요)."
    return "버튼 몇 번이면 돼요."


FOLDER_PACKAGE = "@modelcontextprotocol/server-filesystem"


def config_folders(cfg: McpServerConfig) -> list[str]:
    """filesystem 서버 설정에서 허용된 폴더들 (패키지 이름 뒤의 인자)."""
    for i, a in enumerate(cfg.args):
        if FOLDER_PACKAGE in a:
            return [x for x in cfg.args[i + 1:] if not x.startswith("-")]
    return []


KNOWN_FOLDERS = {"다운로드": "downloads", "문서": "documents", "내 문서": "documents", "바탕화면": "desktop",
                 "바탕 화면": "desktop", "사진": "pictures", "음악": "music", "동영상": "videos", "비디오": "videos"}


def folder_allowed(wanted: str, allowed: list[str]) -> str | None:
    """방부가 보려는 폴더가 이미 허용된 폴더(또는 그 안)이면 그 허용 폴더, 아니면 None.
    Claude가 경로를 틀리게 짐작해도(C:\\Users\\Downloads) 마지막 이름이 같으면 같은 폴더로 본다. '다운로드' 같은 한국어 이름도."""
    import ntpath
    wanted = (wanted or "").strip().strip("'\"")
    if not wanted:
        return None
    name = ntpath.basename(ntpath.normpath(wanted)).lower() or wanted.lower()
    name = KNOWN_FOLDERS.get(name, name)
    want_norm = ntpath.normcase(ntpath.normpath(wanted))
    for folder in allowed:
        norm = ntpath.normcase(ntpath.normpath(folder))
        if want_norm == norm or want_norm.startswith(norm.rstrip("\\") + "\\"):
            return folder
        if ntpath.basename(norm) == name:
            return folder
    return None


def add_folder(cfg: McpServerConfig, folder: str) -> McpServerConfig | None:
    """filesystem 서버에 폴더를 하나 더 허용한 새 설정. 이미 들어 있거나(하위 폴더 포함) 모르는 모양이면 None."""
    import os
    if not any(FOLDER_PACKAGE in a for a in cfg.args):
        return None
    new = os.path.normcase(os.path.normpath(folder))
    for existing in config_folders(cfg):
        e = os.path.normcase(os.path.normpath(existing))
        try:
            if os.path.commonpath([e, new]) == e:
                return None
        except ValueError:
            continue
    from dataclasses import replace
    return replace(cfg, args=[*cfg.args, str(Path(folder))])


# ── MCP 탭의 '연결할 수 있는 프로그램' 카드 ───────────────────────────
# 가장 많이 쓰는 '내 PC 폴더'는 기본으로 켜 두는 대신 추천 표시만: Node.js가 없는 PC에선 첫 화면이 오류가 되고,
# 주인이 고르지 않은 폴더를 열게 되어서.
RECOMMENDED = "folder"
CARD_TEXT = {
    "folder": ("고른 폴더의 파일을 찾고, 읽고, 정리해요. 그림도 보고 설명해요.",
               ("다운로드 폴더 정리해줘", "이 폴더의 그림 설명해줘"),
               "고른 폴더만 열려요. Node.js가 필요한데, 없으면 연결 창에서 설치를 안내해요."),
    "github": ("내 저장소의 이슈·풀 리퀘스트·코드를 찾아보고 정리해요.",
               ("내 GitHub 이슈 정리해줘", "최근 커밋 알려줘"),
               "GitHub 공식 서버 실행 파일과 토큰이 필요해요. 기본은 읽기만 해요."),
    "notion": ("Notion 페이지·데이터베이스를 찾아 읽고, 허락하면 만들거나 고쳐요.",
               ("회의록에서 지난주 결정 찾아줘", "오늘 할 일 페이지 만들어줘"),
               "Node.js와 Notion 토큰이 필요해요. 연결해 준 페이지만 읽을 수 있어요."),
}


@dataclass(frozen=True)
class CatalogCard:
    preset_id: str
    title: str
    summary: str
    examples: tuple[str, ...]
    note: str
    recommended: bool
    connected_as: str          # 이미 연결한 서버 이름 (없으면 "")
    button: str                # 버튼 글자
    button_enabled: bool


def catalog_cards(servers: list[McpServerConfig]) -> list[CatalogCard]:
    """'연결할 수 있는 프로그램' 카드들 (추천이 맨 앞). 연결했으면 '✔ 연결됨', 폴더는 연결 뒤에도 '폴더 더하기'."""
    cards = []
    for preset in sorted(PRESETS, key=lambda p: p.id != RECOMMENDED):
        summary, examples, note = CARD_TEXT.get(preset.id, (preset.summary, preset.examples, ""))
        cfg = configured(preset, servers)
        if cfg is None:
            button, enabled = "연결하기", True
        elif preset.id == "folder":
            button, enabled = "폴더 더하기", True
        else:
            button, enabled = "✔ 연결됨", False
        cards.append(CatalogCard(preset.id, preset.title, summary, tuple(examples), note,
                                 preset.id == RECOMMENDED, cfg.name if cfg else "", button, enabled))
    return cards
