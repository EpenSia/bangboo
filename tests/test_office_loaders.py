"""PowerPoint·Excel·한글 문서에서 글자 꺼내기. 실제 파일 구조를 최소한으로 만들어 시험한다."""

import struct
import sys
import types
import zipfile
import zlib

import pytest

from logic_core.attachments import drop_problem, load_attachment
from logic_core.rag import office
from logic_core.rag.loaders import UnsupportedFile, is_supported, load_text

R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'


def make_zip(path, files: dict):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


def slide(*paras):
    body = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paras)
    return f'<p:sld {P} {A}><p:cSld><p:spTree><p:sp><p:txBody>{body}</p:txBody></p:sp></p:spTree></p:cSld></p:sld>'


# ── PowerPoint ─────────────────────────────────────────────
def test_pptx_slides_in_number_order_with_notes(tmp_path):
    path = make_zip(tmp_path / "발표.pptx", {
        "ppt/slides/slide10.xml": slide("마지막 장"),
        "ppt/slides/slide2.xml": slide("둘째 장 제목", "본문 한 줄"),
        "ppt/slides/slide1.xml": slide("표지"),
        "ppt/slides/_rels/slide2.xml.rels":
            f'<Relationships {REL}><Relationship Id="rId2" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" '
            'Target="../notesSlides/notesSlide7.xml"/></Relationships>',
        "ppt/notesSlides/notesSlide7.xml": slide("여기서 숫자를 강조", "2"),
    })
    text = load_text(path)
    assert text.index("## 슬라이드 1\n표지") < text.index("## 슬라이드 2") < text.index("## 슬라이드 3\n마지막 장")
    assert "둘째 장 제목\n본문 한 줄" in text
    assert "(발표자 메모) 여기서 숫자를 강조" in text and "/ 2" not in text   # 쪽 번호 자리는 뺌


# ── Excel ──────────────────────────────────────────────────
def xlsx(tmp_path, sheet_xml, shared=None, name="표.xlsx"):
    files = {
        "xl/workbook.xml": f'<workbook {S} {R}><sheets><sheet name="매출" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships {REL}><Relationship Id="rId1" '
                                      'Type="http://x/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet {S}><sheetData>{sheet_xml}</sheetData></worksheet>',
    }
    if shared is not None:
        items = "".join(f"<si><t>{s}</t></si>" for s in shared)
        files["xl/sharedStrings.xml"] = f'<sst {S}>{items}</sst>'
    return make_zip(tmp_path / name, files)


def test_xlsx_rows_as_tab_separated_with_gaps(tmp_path):
    path = xlsx(tmp_path,
                '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>'
                '<row r="2"><c r="A2" t="inlineStr"><is><t>1분기</t></is></c><c r="B2"><v>1200</v></c>'
                '<c r="C2" t="b"><v>1</v></c></row>'
                '<row r="3"><c r="A3"/></row>',
                shared=["분기", "달성"])
    text = load_text(path)
    assert text.splitlines() == ["## 시트: 매출", "분기\t\t달성", "1분기\t1200\tTRUE"]


def test_xlsx_absolute_target_and_row_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "MAX_SHEET_ROWS", 2)
    rows = "".join(f'<row r="{i}"><c r="A{i}"><v>{i}</v></c></row>' for i in range(1, 6))
    path = make_zip(tmp_path / "큰표.xlsx", {
        "xl/workbook.xml": f'<workbook {S} {R}><sheets><sheet name="S" sheetId="1" r:id="rId9"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships {REL}><Relationship Id="rId9" Type="x" '
                                      'Target="/xl/worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet {S}><sheetData>{rows}</sheetData></worksheet>',
    })
    text = load_text(path)
    assert "1\n2" in text and "\n3" not in text and "앞 2행만" in text


# ── 한글 HWPX ──────────────────────────────────────────────
def test_hwpx_sections(tmp_path):
    hp = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'
    sec = lambda *ps: f'<hs:sec xmlns:hs="x" {hp}>' + "".join(
        f"<hp:p><hp:run><hp:t>{t}</hp:t></hp:run></hp:p>" for t in ps) + "</hs:sec>"
    path = make_zip(tmp_path / "보고서.hwpx", {
        "Contents/section1.xml": sec("둘째 구역"),
        "Contents/section0.xml": sec("제목", "첫 문단"),
        "mimetype": "application/hwp+zip",
    })
    assert load_text(path) == "제목\n첫 문단\n둘째 구역"


def test_hwpx_without_body_is_refused(tmp_path):
    path = make_zip(tmp_path / "빈.hwpx", {"mimetype": "application/hwp+zip"})
    with pytest.raises(UnsupportedFile, match="본문"):
        load_text(path)


# ── 한글 HWP 5.0 ────────────────────────────────────────────
def record(tag, payload: bytes) -> bytes:
    size = len(payload)
    if size >= 0xFFF:
        return struct.pack("<I", tag | (0xFFF << 20)) + struct.pack("<I", size) + payload
    return struct.pack("<I", tag | (size << 20)) + payload


def utf16(text):
    return text.encode("utf-16-le")


def test_para_text_skips_controls_and_keeps_tabs():
    table_ctrl = struct.pack("<H", 11) + b"\x00" * 14          # 표 같은 확장 컨트롤: 8칸
    tab = struct.pack("<H", 9) + b"\x00" * 14                  # 탭: 8칸, 글자는 \t
    data = utf16("앞") + table_ctrl + utf16("뒤") + tab + utf16("끝") + struct.pack("<H", 13)
    assert office.para_text(data) == "앞뒤\t끝\n"


def test_section_text_reads_only_para_text_records():
    raw = (record(66, b"\x01\x02") + record(office.HWPTAG_PARA_TEXT, utf16("첫 문단") + struct.pack("<H", 13))
           + record(68, b"x" * 10) + record(office.HWPTAG_PARA_TEXT, utf16("긴 문단 " * 600)))   # 큰 레코드(확장 길이)
    text = office.section_text(raw)
    assert text.startswith("첫 문단\n긴 문단") and text.count("긴 문단") == 600


class FakeOle:
    def __init__(self, streams):
        self.streams = streams
        self.closed = False

    def exists(self, name):
        return name in self.streams

    def listdir(self):
        return [name.split("/") for name in self.streams]

    def openstream(self, entry):
        import io
        key = entry if isinstance(entry, str) else "/".join(entry)
        return io.BytesIO(self.streams[key])

    def close(self):
        self.closed = True


def fake_olefile(monkeypatch, streams, is_ole=True):
    created = []

    def open_(path):
        created.append(FakeOle(streams))
        return created[-1]
    mod = types.SimpleNamespace(isOleFile=lambda p: is_ole, OleFileIO=open_)
    monkeypatch.setitem(sys.modules, "olefile", mod)
    return created


def hwp_header(flags):
    return b"HWP Document File".ljust(32, b"\x00") + struct.pack("<I", 0x05000000) + struct.pack("<I", flags)


def deflate(data):
    c = zlib.compressobj(wbits=-15)
    return c.compress(data) + c.flush()


def test_hwp_compressed_sections_in_order(tmp_path, monkeypatch):
    s0 = record(office.HWPTAG_PARA_TEXT, utf16("1장 개요"))
    s1 = record(office.HWPTAG_PARA_TEXT, utf16("2장 결론"))
    opened = fake_olefile(monkeypatch, {
        "FileHeader": hwp_header(0x1),
        "BodyText/Section1": deflate(s1),
        "BodyText/Section0": deflate(s0),
        "DocInfo": b"",
    })
    path = tmp_path / "공문.hwp"
    path.write_bytes(b"x")
    assert load_text(path) == "1장 개요\n2장 결론"
    assert opened[0].closed


@pytest.mark.parametrize("flags, word", [(0x2, "암호"), (0x4, "배포용")])
def test_hwp_password_or_distribution_refused(tmp_path, monkeypatch, flags, word):
    fake_olefile(monkeypatch, {"FileHeader": hwp_header(flags), "BodyText/Section0": b""})
    path = tmp_path / "잠긴.hwp"
    path.write_bytes(b"x")
    with pytest.raises(UnsupportedFile, match=word):
        load_text(path)


def test_hwp_not_ole_refused(tmp_path, monkeypatch):
    fake_olefile(monkeypatch, {}, is_ole=False)
    path = tmp_path / "가짜.hwp"
    path.write_bytes(b"x")
    with pytest.raises(UnsupportedFile, match="5.0"):
        load_text(path)


def test_hwp_without_olefile_explains(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "olefile", None)       # import 하면 ImportError
    path = tmp_path / "문서.hwp"
    path.write_bytes(b"x")
    with pytest.raises(UnsupportedFile, match="olefile"):
        load_text(path)


# ── 형식 안내·첨부 연결 ────────────────────────────────────
def test_legacy_formats_get_save_as_hint(tmp_path):
    for ext, new in ((".xls", ".xlsx"), (".ppt", ".pptx"), (".doc", ".docx")):
        p = tmp_path / f"예전{ext}"
        p.write_bytes(b"x")
        assert new in drop_problem(p)
        with pytest.raises(UnsupportedFile, match="예전 형식"):
            load_text(p)


def test_new_formats_supported_for_index_and_drop(tmp_path):
    for ext in (".pptx", ".xlsx", ".hwp", ".hwpx"):
        p = tmp_path / f"문서{ext}"
        p.write_bytes(b"x")
        assert is_supported(p) and drop_problem(p) is None


def test_big_office_file_allowed_beyond_text_limit(tmp_path):
    path = make_zip(tmp_path / "그림많은.pptx", {"ppt/slides/slide1.xml": slide("제목만"),
                                                 "ppt/media/big.bin": b"\x00" * (3 * 1024 * 1024)})
    assert "제목만" in load_attachment(path).text       # 글 파일 한도(2MB)보다 크지만 글자는 적음


def test_xlsx_via_openpyxl_if_available(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "인원"
    ws.append(["부서", "인원"])
    ws.append(["개발", 12])
    path = tmp_path / "진짜.xlsx"
    wb.save(path)
    text = load_text(path)
    assert "## 시트: 인원" in text and "부서\t인원" in text and "개발\t12" in text


def test_pptx_via_python_pptx_if_available(tmp_path):
    pptx = pytest.importorskip("pptx")
    prs = pptx.Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "분기 실적"
    s.placeholders[1].text = "매출 12% 증가"
    s.notes_slide.notes_text_frame.text = "강조할 것"
    path = tmp_path / "진짜.pptx"
    prs.save(path)
    text = load_text(path)
    assert "분기 실적" in text and "매출 12% 증가" in text and "(발표자 메모) 강조할 것" in text
