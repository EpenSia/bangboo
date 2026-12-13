"""방부가 쓰는 폴더 위치.

- 리소스 폴더: 기본 그림, 설정 예시처럼 '읽기만' 하는 파일
    개발 중: 프로젝트 폴더 / .exe: PyInstaller가 풀어 둔 폴더 (sys._MEIPASS)
- 사용자 폴더: 기억, 상태, 설정, 로그처럼 '쓰는' 파일
    개발 중: 프로젝트 폴더 (지금까지처럼 data/, config/)
    .exe: %LOCALAPPDATA%\\BangbooButler  (설치 폴더와 분리 → 업데이트해도 기억이 남음)

프로그램은 시작할 때 사용자 폴더로 이동(chdir)해서, 코드 곳곳의 "data/…" 상대 경로가 그대로 동작한다.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_FOLDER = "BangbooButler"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def project_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def resource_dir() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return project_dir()


def user_dir() -> Path:
    if is_frozen():
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_FOLDER
    return project_dir()


def resource(*parts: str) -> Path:
    return resource_dir().joinpath(*parts)


def prepare_user_dir(target: Path | None = None) -> Path:
    """사용자 폴더를 만들고, 설정 파일이 없으면 예시를 복사해 둔다. 만든 폴더를 돌려준다."""
    target = target or user_dir()
    (target / "data").mkdir(parents=True, exist_ok=True)
    settings = target / "config" / "settings.json"
    example = resource("config", "settings.example.json")
    if not settings.exists() and example.exists():
        settings.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(example, settings)
    return target


def own_paths() -> list[Path]:
    """방부 자신의 파일이 있는 곳 (보안 감시가 자기 자신을 의심하지 않도록 제외)."""
    paths = [resource_dir()]
    if is_frozen():
        paths.append(Path(sys.executable).resolve().parent)
    return paths


def ensure_std_streams() -> list[str]:
    """콘솔 없는 .exe(PyInstaller console=False)에선 sys.stdout·sys.stderr가 None이다.
    그러면 진행률 표시(tqdm)나 print를 쓰는 라이브러리가 'NoneType'의 write를 부르다 AttributeError로 죽음
    (예: 의미 검색 모델 fastembed를 불러올 때). 빈 곳(os.devnull)으로 이어 둔다. 바꾼 이름 목록을 돌려줌."""
    fixed = []
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            fixed.append(name)
    return fixed
