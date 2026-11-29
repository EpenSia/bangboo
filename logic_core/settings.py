"""방부 설정 파일(config/settings.json) 읽기·쓰기.

settings.json에는 개인 앱 경로가 들어가므로 Git에 올리지 않는다.
처음에는 config/settings.example.json을 복사해서 만든다.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

from logic_core.abilities.cleanup import CleanupSettings
from logic_core.abilities.web import DEFAULT_BOOKMARKS
from logic_core.rag.assistant import RagSettings
from logic_core.persona import CharacterProfile

DEFAULT_LOCATION = {"name": "서울", "latitude": 37.5665, "longitude": 126.9780}


@dataclass
class Settings:
    location: dict = field(default_factory=lambda: dict(DEFAULT_LOCATION))
    # {"앱 이름": {"path": "...", "aliases": ["별칭", ...]}}
    apps: dict = field(default_factory=dict)
    character: CharacterProfile = field(default_factory=CharacterProfile)
    # {"사이트 이름": {"url": "https://...", "aliases": [...]}} — 처음엔 기본 즐겨찾기
    bookmarks: dict = field(default_factory=lambda: copy.deepcopy(DEFAULT_BOOKMARKS))
    browser: str = ""          # 웹을 열 브라우저 (등록된 앱 이름). 비우면 기본 브라우저
    documents_dir: str = ""    # 문서를 저장할 폴더. 비우면 문서\방부 문서
    cleanup: CleanupSettings = field(default_factory=CleanupSettings)   # 임시 파일 자동 정리
    rag: RagSettings = field(default_factory=RagSettings)                # 문서 검색 (등록한 폴더)
    path: Path = Path("config/settings.json")   # 저장할 위치 (파일 내용에는 안 들어감)

    @classmethod
    def load(cls, path: str | Path = "config/settings.json") -> Settings:
        path = Path(path)
        if not path.exists():
            return cls(path=path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            location=data.get("location") or dict(DEFAULT_LOCATION),
            apps=data.get("apps") or {},
            character=CharacterProfile.from_dict(data.get("character")),
            bookmarks=data["bookmarks"] if isinstance(data.get("bookmarks"), dict) else copy.deepcopy(DEFAULT_BOOKMARKS),
            browser=str(data.get("browser") or ""),
            documents_dir=str(data.get("documents_dir") or ""),
            cleanup=CleanupSettings.from_dict(data.get("cleanup")),
            rag=RagSettings.from_dict(data.get("rag")),
            path=path,
        )

    def save(self) -> None:
        """설정 창에서 바꾼 값을 저장한다. 파일에 있던 다른 항목(직접 넣은 것)은 그대로 둔다."""
        data = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                # 직접 고친 파일이 깨져 있으면 덮어쓰지 않음 (앱 경로 등을 잃지 않게)
                raise ValueError(f"{self.path} 파일 형식이 깨져 있어서 저장하지 않았어요. 파일을 확인해 주세요. ({e})") from e
        data.update({
            "location": self.location, "apps": self.apps, "character": self.character.to_dict(),
            "bookmarks": self.bookmarks, "browser": self.browser, "documents_dir": self.documents_dir,
            "cleanup": self.cleanup.to_dict(), "rag": self.rag.to_dict(),
        })
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def documents_folder(self) -> Path:
        from logic_core.abilities.documents import default_documents_dir
        return Path(self.documents_dir) if self.documents_dir.strip() else default_documents_dir()
