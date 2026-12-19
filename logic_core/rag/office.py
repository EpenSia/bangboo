"""PowerPoint(.pptx)·Excel(.xlsx)·한글(.hwpx/.hwp) 문서에서 글자만 꺼내는 부분.

- .pptx/.xlsx/.hwpx는 압축(zip) 안의 XML이라 추가 패키지 없이 읽는다.
- .hwp(한글 5.0)는 OLE 복합 파일이라 olefile이 필요하다 (pip install olefile).
  본문(BodyText/SectionN)은 보통 압축돼 있어 풀고, 문단 글자 레코드(HWPTAG_PARA_TEXT)만 모은다.
  암호가 걸린 문서·배포용 문서는 읽지 않는다.

그림·도형·서식은 버리고 사람이 읽는 글자만 남긴다. 내용이 크면 앞부분만 (MAX_XML_BYTES, 행 수 제한).
"""

from __future__ import annotations

import re
import struct
import zipfile
import zlib
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET

MAX_XML_BYTES = 30 * 1024 * 1024      # 압축 안 XML 하나를 풀었을 때 최대 크기 (압축 폭탄 대비)
MAX_SHEET_ROWS = 2000                 # 시트마다 읽을 최대 행 수
MAX_SHEET_COLS = 60


class OfficeError(Exception):
    """읽을 수 없는 문서 (이유는 사람이 읽는 한국어)."""


def _read_member(z: zipfile.ZipFile, name: str) -> bytes:
    info = z.getinfo(name)
    if info.file_size > MAX_XML_BYTES:
        raise OfficeError("문서 안 내용이 너무 커요")
    return z.read(info)


def _xml(z: zipfile.ZipFile, name: str) -> ET.Element:
    return ET.fromstring(_read_member(z, name))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _number(name: str) -> int:
    m = re.search(r"(\d+)\.xml$", name)
    return int(m.group(1)) if m else 0


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """part의 관계 파일 → {Id: (Type 끝부분, 실제 경로)}"""
    p = PurePosixPath(part)
    rels_name = str(p.parent / "_rels" / (p.name + ".rels"))
    if rels_name not in z.namelist():
        return {}
    out = {}
    for rel in _xml(z, rels_name):
        target = rel.get("Target", "")
        if target.startswith("/"):
            path = target.lstrip("/")
        else:
            parts: list[str] = []
            for seg in (p.parent / target).parts:
                if seg == "..":
                    if parts:
                        parts.pop()
                elif seg != ".":
                    parts.append(seg)
            path = "/".join(parts)
        out[rel.get("Id", "")] = (rel.get("Type", "").rsplit("/", 1)[-1], path)
    return out


def _paragraph_texts(root: ET.Element, para_tag: str, text_tag: str) -> list[str]:
    lines = []
    for para in root.iter():
        if _local(para.tag) != para_tag:
            continue
        text = "".join(t.text or "" for t in para.iter() if _local(t.tag) == text_tag)
        if text.strip():
            lines.append(text)
    return lines


# ── PowerPoint ─────────────────────────────────────────────
def read_pptx(path) -> str:
    with zipfile.ZipFile(path) as z:
        slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=_number)
        parts = []
        for i, name in enumerate(slides, 1):
            lines = _paragraph_texts(_xml(z, name), "p", "t")
            notes = []
            for kind, target in _rels(z, name).values():
                if kind == "notesSlide" and target in z.namelist():
                    # 메모 슬라이드에는 슬라이드 번호 자리 글자(숫자만)도 있어서 뺌
                    notes = [t for t in _paragraph_texts(_xml(z, target), "p", "t") if not t.strip().isdigit()]
            block = f"## 슬라이드 {i}\n" + ("\n".join(lines) if lines else "(글자 없음)")
            if notes:
                block += "\n(발표자 메모) " + " / ".join(notes)
            parts.append(block)
    return "\n\n".join(parts)


# ── Excel ──────────────────────────────────────────────────
def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    if not letters:
        return 0
    n = 0
    for ch in letters.group(0):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    out = []
    for si in _xml(z, "xl/sharedStrings.xml"):
        if _local(si.tag) == "si":
            # 발음 표기(rPh) 안의 글자는 빼고 본 글자만
            out.append("".join(t.text or "" for t in si.iter() if _local(t.tag) == "t" and not _in_phonetic(si, t)))
    return out


def _in_phonetic(si: ET.Element, target: ET.Element) -> bool:
    for rph in si.iter():
        if _local(rph.tag) == "rPh" and any(t is target for t in rph.iter()):
            return True
    return False


def _cell_value(c: ET.Element, shared: list[str]) -> str:
    kind = c.get("t", "n")
    v = next((x.text or "" for x in c if _local(x.tag) == "v"), "")
    if kind == "s":
        try:
            return shared[int(v)]
        except (ValueError, IndexError):
            return ""
    if kind == "inlineStr":
        return "".join(t.text or "" for t in c.iter() if _local(t.tag) == "t")
    if kind == "b":
        return "TRUE" if v == "1" else "FALSE"
    return v


def read_xlsx(path) -> str:
    with zipfile.ZipFile(path) as z:
        shared = _shared_strings(z)
        rels = _rels(z, "xl/workbook.xml")
        sheets = []
        for el in _xml(z, "xl/workbook.xml").iter():
            if _local(el.tag) == "sheet":
                rid = next((v for k, v in el.attrib.items() if _local(k) == "id"), "")
                target = rels.get(rid, ("", ""))[1]
                if target in z.namelist():
                    sheets.append((el.get("name", "시트"), target))
        parts = []
        for name, target in sheets:
            rows, cut = [], False
            for row in _xml(z, target).iter():
                if _local(row.tag) != "row":
                    continue
                if len(rows) >= MAX_SHEET_ROWS:
                    cut = True
                    break
                cells: dict[int, str] = {}
                for c in row:
                    if _local(c.tag) == "c":
                        col = _col_index(c.get("r", ""))
                        if col < MAX_SHEET_COLS:
                            cells[col] = _cell_value(c, shared).replace("\t", " ").replace("\n", " ")
                if any(v.strip() for v in cells.values()):
                    width = max(cells) + 1
                    rows.append("\t".join(cells.get(i, "") for i in range(width)).rstrip("\t"))
            block = f"## 시트: {name}\n" + ("\n".join(rows) if rows else "(빈 시트)")
            if cut:
                block += f"\n(앞 {MAX_SHEET_ROWS:,}행만 읽었어요)"
            parts.append(block)
    return "\n\n".join(parts)


# ── 한글 (HWPX: 압축 XML) ───────────────────────────────────
def read_hwpx(path) -> str:
    with zipfile.ZipFile(path) as z:
        sections = sorted((n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)), key=_number)
        if not sections:
            raise OfficeError("한글 문서의 본문을 찾지 못했어요")
        lines: list[str] = []
        for name in sections:
            lines += _paragraph_texts(_xml(z, name), "p", "t")
    return "\n".join(lines)


# ── 한글 (HWP 5.0: OLE 복합 파일) ────────────────────────────
HWPTAG_PARA_TEXT = 67           # HWPTAG_BEGIN(16) + 51
# 글자 자리를 8칸(16바이트) 차지하는 컨트롤: 인라인(4~9, 19, 20), 확장(1~3, 11, 12, 14~18, 21~23)
_WIDE_CONTROLS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def para_text(data: bytes) -> str:
    """HWPTAG_PARA_TEXT 레코드 내용(UTF-16LE) → 글자. 표·그림 같은 컨트롤 자리는 건너뜀."""
    out = []
    i, n = 0, len(data) // 2
    while i < n:
        code = struct.unpack_from("<H", data, i * 2)[0]
        if code >= 32:
            out.append(chr(code))
            i += 1
        elif code in _WIDE_CONTROLS:
            if code == 9:
                out.append("\t")
            i += 8
        else:
            if code in (10, 13):
                out.append("\n")
            i += 1
    return "".join(out)


def section_text(raw: bytes) -> str:
    """BodyText/SectionN 스트림(압축 푼 것) → 문단 글자."""
    out, pos = [], 0
    while pos + 4 <= len(raw):
        header = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        tag, size = header & 0x3FF, (header >> 20) & 0xFFF
        if size == 0xFFF:
            if pos + 4 > len(raw):
                break
            size = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
        if tag == HWPTAG_PARA_TEXT:
            text = para_text(raw[pos:pos + size]).strip("\n")
            if text.strip():
                out.append(text)
        pos += size
    return "\n".join(out)


def read_hwp(path) -> str:
    try:
        import olefile
    except ImportError as e:
        raise OfficeError("한글(.hwp) 파일을 읽으려면 olefile이 필요해요 (pip install olefile)") from e
    if not olefile.isOleFile(str(path)):
        raise OfficeError("한글 5.0 형식(.hwp)이 아니에요")
    ole = olefile.OleFileIO(str(path))
    try:
        if not ole.exists("FileHeader"):
            raise OfficeError("한글 문서의 머리 정보를 찾지 못했어요")
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack_from("<I", header, 36)[0] if len(header) >= 40 else 0
        if flags & 0x2:
            raise OfficeError("암호가 걸린 한글 문서라 읽지 못해요")
        if flags & 0x4:
            raise OfficeError("배포용 한글 문서라 읽지 못해요 (일반 문서로 저장해서 놓아 주세요)")
        compressed = bool(flags & 0x1)
        sections = sorted((e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText" and e[1].startswith("Section")),
                          key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
        if not sections:
            raise OfficeError("한글 문서의 본문을 찾지 못했어요")
        texts = []
        for entry in sections:
            raw = ole.openstream(entry).read()
            if compressed:
                d = zlib.decompressobj(-15)
                raw = d.decompress(raw, MAX_XML_BYTES)
            texts.append(section_text(raw))
        return "\n".join(t for t in texts if t)
    finally:
        ole.close()
