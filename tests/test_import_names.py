"""한 파일 안에서 서로 다른 곳의 같은 이름을 가져와 앞의 것을 덮어쓰지 않게 (예: 캐릭터 PRESETS ↔ MCP PRESETS)."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
FILES = sorted([*ROOT.glob("desktop/*.py"), *ROOT.glob("logic_core/**/*.py")])


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_shadowed_module_level_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    seen: dict[str, str] = {}
    for node in tree.body:                                   # 모듈 맨 위 수준의 import만
        if not isinstance(node, ast.ImportFrom) or node.module is None:
            continue
        for alias in node.names:
            name = alias.asname or alias.name
            origin = f"{node.module}.{alias.name}"
            assert seen.get(name, origin) == origin, f"'{name}'을(를) {seen.get(name)}과 {origin}에서 둘 다 가져옴"
            seen[name] = origin
