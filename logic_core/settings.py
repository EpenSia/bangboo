"""방부 설정 파일(config/settings.json) 읽기.

settings.json에는 개인 앱 경로가 들어가므로 Git에 올리지 않는다.
처음에는 config/settings.example.json을 복사해서 만든다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_LOCATION = {"name": "서울", "latitude": 37.5665, "longitude": 126.9780}


@dataclass
class Settings:
    location: dict = field(default_factory=lambda: dict(DEFAULT_LOCATION))
    # {"앱 이름": {"path": "...", "aliases": ["별칭", ...]}}
    apps: dict = field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path = "config/settings.json") -> Settings:
        path = Path(path)
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            location=data.get("location") or dict(DEFAULT_LOCATION),
            apps=data.get("apps") or {},
        )
