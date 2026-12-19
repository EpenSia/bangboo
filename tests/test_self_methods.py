"""클래스 안에서 부르는 self._함수()가 그 클래스(또는 같은 파일의 부모 클래스)에 실제로 있는지.

편집 실수로 함수가 다른 클래스에 들어가면 화면을 열 때에야 AttributeError가 나서, 미리 잡는다.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
FILES = sorted([*ROOT.glob("desktop/*.py"), *ROOT.glob("logic_core/**/*.py")])


def _defined(cls: ast.ClassDef, classes: dict[str, ast.ClassDef], seen=None) -> set[str] | None:
    """클래스와 같은 파일 부모들이 정의한 이름. 파일 밖 부모(직접 만든 것)가 있으면 None (확인 못 함)."""
    seen = seen or set()
    names = set()
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    for base in cls.bases:
        name = base.id if isinstance(base, ast.Name) else None
        if name in classes and name not in seen:
            more = _defined(classes[name], classes, seen | {name})
            if more is None:
                return None
            names |= more
        elif name is not None and not name.startswith("Q") and name not in ("object", "Exception", "Protocol"):
            return None          # Qt가 아닌 다른 파일의 부모: 그쪽 함수까지는 여기서 모름
    return names


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_private_self_calls_exist(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
    for cls in classes.values():
        defined = _defined(cls, classes)
        if defined is None:
            continue
        assigned = {t.attr for n in ast.walk(cls) if isinstance(n, (ast.Assign, ast.AnnAssign))
                    for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
                    if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self"}
        for node in ast.walk(cls):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "self"
                    and node.func.attr.startswith("_") and not node.func.attr.startswith("__")):
                name = node.func.attr
                assert name in defined or name in assigned, \
                    f"{cls.name}에서 self.{name}()을 부르는데 그 클래스에 없음 (줄 {node.lineno})"
