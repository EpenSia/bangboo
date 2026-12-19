"""문서 파일에서 글자를 꺼내는 부분.

- 텍스트 계열(.txt .md 코드 .json .csv .html ...)은 그대로 읽는다 (UTF-8 → CP949 순서로 시도).
- .docx는 추가 패키지 없이 압축을 풀어 본문 XML에서 글자만 꺼낸다.
- .pdf는 pypdf가 설치돼 있을 때만 읽는다. (pip install pypdf)
- .pptx·.xlsx·.hwpx는 압축 안의 XML에서, .hwp는 olefile로 글자만 꺼낸다 (office.py).

민감한 파일은 내용과 상관없이 아예 읽지 않는다 (API 키, 인증서, 비밀번호 파일 등).
"""

from __future__ import annotations

import fnmatch
import html
import re
import zipfile
from pathlib import Path

TEXT_EXTS = {
    ".txt", ".md", ".markdown", ".rst", ".log",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs",
    ".rb", ".php", ".swift", ".sql", ".sh", ".ps1", ".bat",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml", ".csv", ".tsv",
    ".html", ".htm", ".css",
}
OFFICE_EXTS = {".pptx", ".xlsx", ".hwpx", ".hwp"}
DOC_EXTS = {".docx", ".pdf"} | OFFICE_EXTS
SUPPORTED_EXTS = TEXT_EXTS | DOC_EXTS
# 예전 바이너리 형식: 읽지 못하니 새 형식으로 저장해 달라고 안내
LEGACY_EXTS = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}

MAX_FILE_BYTES = 2 * 1024 * 1024        # 글 파일: 이보다 크면 건너뜀 (로그·데이터 덤프 등)
# 문서 파일은 그림이 들어 있어 커도 글자는 적으니 한도를 넉넉히 (글자만 꺼냄)
DOC_MAX_BYTES = {".pdf": 30 * 1024 * 1024, ".docx": 50 * 1024 * 1024, ".pptx": 100 * 1024 * 1024,
                 ".xlsx": 30 * 1024 * 1024, ".hwpx": 50 * 1024 * 1024, ".hwp": 50 * 1024 * 1024}


def size_limit(path: Path) -> int:
    return DOC_MAX_BYTES.get(path.suffix.lower(), MAX_FILE_BYTES)

# 절대 읽지 않는 것 (이름 기준, 대소문자 무시)
SECRET_PATTERNS = [
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.pfx", "*.p12", "*.crt", "*.cer", "*.kdbx",
    "id_rsa*", "id_ed25519*", "id_ecdsa*", "*credential*", "*secret*", "*password*", "*passwd*",
    ".npmrc", ".pypirc", ".netrc", ".git-credentials", "token*.json", "*.sqlite", "*.db",
]
SKIP_DIRS = {".git", ".svn", ".hg", ".venv", "venv", "node_modules", "__pycache__", ".idea", ".vscode",
             "dist", "build", "target", "obj", ".pytest_cache", ".mypy_cache", "site-packages", "$recycle.bin"}


def is_secret(path: Path) -> bool:
    name = path.name.lower()
    return any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_PATTERNS)


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTS and not is_secret(path)


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    xml = re.sub(r"</w:p>", "\n", xml)                 # 문단 끝 → 줄바꿈
    xml = re.sub(r"<w:tab/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)                 # 나머지 태그 제거
    return html.unescape(text)


def _read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise UnsupportedFile("PDF를 읽으려면 pypdf가 필요해요 (pip install pypdf)")
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", text)
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


class UnsupportedFile(Exception):
    pass


def _read_office(path: Path, ext: str) -> str:
    from logic_core.rag import office
    reader = {".pptx": office.read_pptx, ".xlsx": office.read_xlsx,
              ".hwpx": office.read_hwpx, ".hwp": office.read_hwp}[ext]
    try:
        return reader(path)
    except office.OfficeError as e:
        raise UnsupportedFile(str(e)) from e


def load_text(path: Path) -> str:
    """파일에서 글자를 꺼낸다. 읽을 수 없거나 읽으면 안 되는 파일이면 UnsupportedFile."""
    if is_secret(path):
        raise UnsupportedFile("민감한 파일이라 읽지 않아요")
    ext = path.suffix.lower()
    if ext in LEGACY_EXTS:
        raise UnsupportedFile(f"예전 형식({ext})이라 읽지 못해요. {LEGACY_EXTS[ext]}로 다시 저장해 주세요")
    if ext not in SUPPORTED_EXTS:
        raise UnsupportedFile("지원하지 않는 형식이에요")
    try:
        if path.stat().st_size > size_limit(path):
            raise UnsupportedFile("파일이 너무 커요")
        if ext == ".docx":
            return _read_docx(path)
        if ext == ".pdf":
            return _read_pdf(path)
        if ext in OFFICE_EXTS:
            return _read_office(path, ext)
        text = _read_text(path)
        return _strip_html(text) if ext in (".html", ".htm") else text
    except UnsupportedFile:
        raise
    except (OSError, KeyError, zipfile.BadZipFile, ValueError) as e:
        raise UnsupportedFile(f"읽지 못했어요 ({e})") from e
    except Exception as e:   # pypdf 내부 오류 등
        raise UnsupportedFile(f"읽지 못했어요 ({type(e).__name__})") from e
