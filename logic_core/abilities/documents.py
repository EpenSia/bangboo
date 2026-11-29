"""문서 작성 능력: 요청받은 글을 써서 .txt로 저장하고 메모장(기본 편집기)으로 연다.

메모장에 키보드로 글을 '쳐 넣는' 방식은 창이 가려지거나 포커스가 바뀌면 깨지기 쉽다.
→ 파일로 저장한 다음 여는 방식이 결과는 같고 훨씬 안정적이다.

안전 원칙
- 정해진 문서 폴더 안에만 만든다. (LLM이 경로를 정하지 못함)
- 기존 파일은 절대 덮어쓰지 않는다. 같은 이름이 있으면 (2), (3)을 붙인다.
"""

from __future__ import annotations

import os
import re
import subprocess
from datetime import date
from pathlib import Path
from typing import Callable

from logic_core.tools import Tool, ToolError

DOC_SYSTEM = """너는 문서 작성 도우미다. 주인의 요청에 맞는 문서를 한국어로 쓴다.
- 메모장에서 보기 좋게 일반 텍스트로 쓴다. 마크다운 기호(#, **, 표)는 쓰지 않고, 제목·번호·'-' 목록과 빈 줄로 정리한다.
- 첫 줄은 문서 제목이다.
- 모르는 사실(가격, 영업시간 등)은 지어내지 말고 '확인 필요'라고 적는다.
- 문서 본문만 출력한다. 앞뒤 인사말은 쓰지 않는다."""
MAX_TITLE_LEN = 40
MAX_REQUEST_LEN = 2000

Writer = Callable[[str], str]   # 요청 → 문서 내용
Opener = Callable[[Path], None]


def default_documents_dir() -> Path:
    return Path.home() / "Documents" / "방부 문서"


def safe_filename(title: str) -> str:
    """파일 이름에 못 쓰는 글자를 빼고 길이를 줄인다. '../' 같은 경로 이동도 막는다."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:MAX_TITLE_LEN].strip() or "방부 문서"


def unique_path(folder: Path, stem: str, suffix: str = ".txt") -> Path:
    path = folder / f"{stem}{suffix}"
    n = 2
    while path.exists():
        path = folder / f"{stem} ({n}){suffix}"
        n += 1
    return path


def default_opener(path: Path) -> None:
    if hasattr(os, "startfile"):
        os.startfile(str(path))          # .txt 기본 프로그램 (보통 메모장)
    else:
        subprocess.Popen(["xdg-open", str(path)])


def write_document(args: dict, folder: Path, writer: Writer, opener: Opener, today: date | None = None) -> str:
    title = safe_filename(str(args.get("title", "")))
    request = str(args.get("request", "")).strip()
    if not request:
        raise ToolError("어떤 문서를 쓸지 알려 주세요.")
    if len(request) > MAX_REQUEST_LEN:
        raise ToolError("요청이 너무 길어요.")

    content = writer(f"문서 제목: {title}\n요청: {request}").strip()
    if not content:
        raise ToolError("문서를 쓰지 못했어요.")

    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{(today or date.today()).isoformat()} {title}"
    path = unique_path(folder, stem)
    path.write_text(content + "\n", encoding="utf-8")
    try:
        opener(path)
    except OSError as e:
        return f"'{path.name}'을(를) 저장했지만 열지는 못했어요 ({e}). 위치: {path}"
    return f"'{path.name}'을(를) 써서 저장하고 열었어요. 위치: {path}"


def make_document_tool(folder: Path, writer: Writer, opener: Opener = default_opener) -> Tool:
    return Tool(
        name="write_document",
        description=(
            "주인이 요청한 글(여행 계획, 할 일 목록, 메모, 초안 등)을 길게 써서 텍스트 파일로 저장하고 메모장으로 연다. "
            "'메모장에 써줘', '문서로 정리해줘' 같은 요청에 쓴다. 대화 답에는 문서 내용을 다시 쓰지 말고 저장했다고만 말한다."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": f"문서 제목 ({MAX_TITLE_LEN}자 이내)"},
                "request": {"type": "string", "description": "무엇을 어떻게 쓸지 (주인의 조건을 빠짐없이)"},
            },
            "required": ["title", "request"],
        },
        func=lambda args: write_document(args, Path(folder), writer, opener),
        permission="notify",
        describe_action=lambda a: f"'{safe_filename(str(a.get('title', '')))}' 문서를 써서 저장할게요. 조금 걸려요!",
    )


def make_open_folder_tool(folder: Path, opener: Opener = default_opener) -> Tool:
    def run(_args: dict) -> str:
        Path(folder).mkdir(parents=True, exist_ok=True)
        opener(Path(folder))
        return f"문서 폴더를 열었어요. 위치: {folder}"

    return Tool(
        name="open_documents_folder",
        description="방부가 쓴 문서가 저장되는 폴더를 파일 탐색기로 연다.",
        input_schema={"type": "object", "properties": {}},
        func=run,
        permission="notify",
        describe_action=lambda a: "문서 폴더를 열게요.",
    )
