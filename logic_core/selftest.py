"""묶음 점검 (Bangboo.exe --selftest): .exe에 기능별 패키지·파일이 제대로 들어갔는지 확인한다.

개발 환경에서는 잘 되는데 .exe로 묶으면 DLL·데이터 파일이 빠져서 음성 명령·의미 검색만 안 되는 일이 흔하다.
build.ps1이 빌드 직후 이걸 실행해서, 빠진 것이 있으면 친구에게 나눠 주기 전에 알려 준다.
모델 내려받기·네트워크·마이크는 쓰지 않는다 (불러오기와 파일 존재만 확인).
"""

from __future__ import annotations

import importlib
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass
class Check:
    name: str            # 사람이 읽는 이름
    required: bool       # 없으면 방부가 아예 안 되는가 (아니면 그 기능만)
    run: Callable[[], str | None]   # 성공하면 짧은 설명(또는 None), 실패하면 예외


@dataclass
class Result:
    name: str
    required: bool
    ok: bool
    detail: str
    seconds: float


def _imp(*names: str) -> Callable[[], str]:
    def run() -> str:
        versions = []
        for n in names:
            mod = importlib.import_module(n)
            v = getattr(mod, "__version__", "")
            versions.append(f"{n} {v}".strip())
        return ", ".join(versions)
    return run


def _resource(*parts: str) -> Callable[[], str]:
    def run() -> str:
        from logic_core.paths import resource
        path = resource(*parts)
        if not path.exists():
            raise FileNotFoundError(str(path))
        return str(Path(*parts))
    return run


def _whisper_assets() -> str:
    import faster_whisper
    folder = Path(faster_whisper.__file__).parent / "assets"
    files = sorted(p.name for p in folder.glob("*.onnx")) if folder.is_dir() else []
    if not files:
        raise FileNotFoundError(f"{folder} 안에 음성 구간(VAD) 모델 파일이 없어요")
    import ctranslate2   # noqa: F401  (DLL)
    return ", ".join(files)


def _onnx() -> str:
    import onnxruntime
    providers = onnxruntime.get_available_providers()
    if not providers:
        raise RuntimeError("onnxruntime 실행 장치가 없어요")
    return f"onnxruntime {onnxruntime.__version__} ({providers[0]})"


def _qt_media() -> str:
    from PySide6.QtMultimedia import QMediaDevices, QMediaPlayer  # noqa: F401
    return "QtMultimedia"


def _keyring() -> str:
    import keyring
    return type(keyring.get_keyring()).__name__


def _mcp_server() -> str:
    """다른 AI 앱용 방부 MCP 서버(BangbooMCP.exe)가 옆에 있는지. 개발 중에는 실행 파일 대신 모듈을 확인."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve().parent / "BangbooMCP.exe"
        if not exe.exists():
            raise FileNotFoundError(f"{exe.name} 없음")
        return exe.name
    importlib.import_module("logic_core.mcp_server")
    return "logic_core.mcp_server"


CHECKS = [
    Check("Claude API (anthropic)", True, _imp("anthropic", "pydantic", "httpx")),
    Check("키 저장 (keyring)", True, _keyring),
    Check("화면 (PySide6)", True, _imp("PySide6.QtWidgets")),
    Check("소리·마이크 (QtMultimedia)", True, _qt_media),
    Check("기본 그림·설정 예시", True, lambda: (_resource("assets")(), _resource("config", "settings.example.json")())[1]),
    Check("화면 설명·클립보드 그림 (Pillow)", False, _imp("PIL.Image")),
    Check("PDF 읽기 (pypdf)", False, _imp("pypdf")),
    Check("한글 .hwp 읽기 (olefile)", False, _imp("olefile")),
    Check("Edge 목소리 (edge-tts)", False, _imp("edge_tts", "aiohttp", "certifi")),
    Check("음성 명령 (faster-whisper)", False, _imp("faster_whisper", "ctranslate2", "tokenizers")),
    Check("음성 명령 VAD 파일", False, _whisper_assets),
    Check("의미 검색 (fastembed)", False, _imp("fastembed")),
    Check("의미 검색 실행기 (onnxruntime)", False, _onnx),
    Check("다른 AI 앱용 MCP 서버 (BangbooMCP.exe)", False, _mcp_server),
]


def run_checks(checks: list[Check] = CHECKS) -> list[Result]:
    results = []
    for c in checks:
        start = time.monotonic()
        try:
            detail = c.run() or "OK"
            ok = True
        except Exception as e:
            detail, ok = f"{type(e).__name__}: {e}", False
        results.append(Result(c.name, c.required, ok, str(detail)[:300], time.monotonic() - start))
    return results


def report(results: list[Result], version: str = "") -> tuple[str, int]:
    """(보고서 글, 종료 코드). 종료 코드: 0 = 다 됨, 1 = 꼭 필요한 것이 빠짐, 2 = 일부 기능만 빠짐."""
    lines = [f"방부 집사 {version} 묶음 점검 ({'exe' if getattr(sys, 'frozen', False) else '개발 환경'})", ""]
    for r in results:
        mark = "✔" if r.ok else ("✖" if r.required else "△")
        lines.append(f"{mark} {r.name} — {r.detail} ({r.seconds:.1f}초)")
    missing_required = [r for r in results if r.required and not r.ok]
    missing_optional = [r for r in results if not r.required and not r.ok]
    lines.append("")
    if missing_required:
        lines.append(f"✖ 꼭 필요한 것 {len(missing_required)}개가 빠졌어요. 이 .exe는 나눠 주면 안 돼요.")
        code = 1
    elif missing_optional:
        lines.append(f"△ 기능 {len(missing_optional)}개가 빠졌어요. 그 기능만 '패키지가 필요해요'로 안내돼요.")
        code = 2
    else:
        lines.append("✔ 모든 기능이 들어 있어요.")
        code = 0
    return "\n".join(lines), code


def main(out: str | None = None) -> int:
    from logic_core.version import __version__
    text, code = report(run_checks(), __version__)
    if out:
        Path(out).write_text(text, encoding="utf-8-sig")   # BOM: PowerShell 5의 Get-Content가 인코딩 없이도 한글을 읽게
    else:
        try:
            print(text)
        except Exception:
            pass
    return code
