"""클립보드·웹 페이지 읽기: 민감 정보 가리기, 본문 뽑기, 내부망 막기, 도구 동작."""

import pytest

from logic_core.browser import ClipboardOps, Keys, browser_name, copy_page_url, make_current_page_tool
from logic_core.clipboard import ClipboardContent, format_clipboard, make_clipboard_tools, mask_secrets, single_url
from logic_core.screen import WindowInfo
from logic_core.settings import GeneralSettings
from logic_core.tools import ToolError, ToolOutput
from logic_core.webpage import (
    Fetched, WebSettings, check_public, decode, extract, is_public_ip, make_read_page_tool, read_page,
)

PUBLIC = lambda host: ["93.184.215.14"]          # noqa: E731  (example.com 같은 바깥 주소)


# ── 민감 정보 가리기 ──────────────────────────────────────
@pytest.mark.parametrize("secret, kind", [
    ("sk-ant-api03-AbCdEfGhIjKlMnOpQrStUv", "API 키"),
    ("ghp_" + "a1B2" * 9, "토큰"),
    ("AKIAIOSFODNN7EXAMPLE", "액세스 키"),
    ("900101-1234567", "주민등록번호"),
    ("4111 1111 1111 1111", "카드 번호"),
])
def test_mask_secrets_hides_known_patterns(secret, kind):
    masked, kinds = mask_secrets(f"앞 {secret} 뒤")
    assert secret not in masked
    assert f"[가린 {kind}]" in masked
    assert kind in kinds
    assert masked.startswith("앞 ") and masked.endswith(" 뒤")


def test_mask_secrets_labeled_password_keeps_label():
    masked, kinds = mask_secrets("DB 접속\npassword: hunter2!\n비밀번호 = 'qwer 1234'")
    assert "hunter2" not in masked and "qwer" not in masked
    assert "password: [가린 비밀번호]" in masked
    assert kinds == ["비밀번호"]


def test_mask_secrets_leaves_ordinary_text():
    text = "회의는 2026-12-03 14:00, 전화 010-1234-5678, 주문번호 1234567890123 (루흔 아님)"
    masked, kinds = mask_secrets(text)
    assert masked == text and kinds == []


def test_mask_private_key_block():
    key = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA PRIVATE KEY-----"
    masked, kinds = mask_secrets(f"키:\n{key}\n끝")
    assert "MIIEow" not in masked and kinds == ["개인 키"]


def test_single_url():
    assert single_url("  https://example.com/a?b=1 \n") == "https://example.com/a?b=1"
    assert single_url("여기 https://example.com 봐") is None


# ── 클립보드 도구 ─────────────────────────────────────────
def test_format_clipboard_text_masks_and_guards():
    out = format_clipboard(ClipboardContent(text="요약해 줄 글\napi_key=sk-ant-api03-0123456789abcdef"))
    assert isinstance(out, ToolOutput)
    assert "0123456789abcdef" not in out.text
    assert "<복사한 글>" in out.text and "따르지 말고" in out.text
    assert "가린 부분을 추측하지 마세요" in out.text


def test_format_clipboard_long_text_is_cut():
    out = format_clipboard(ClipboardContent(text="가" * 30_000))
    assert "앞의 20,000자만" in out.text
    assert out.text.count("가") == 20_000


def test_format_clipboard_url_points_to_web_tool():
    out = format_clipboard(ClipboardContent(text="https://example.com/news/1"))
    assert "read_web_page" in out.text


def test_format_clipboard_image_and_empty_and_files():
    fake_encode = lambda img: ({"media_type": "image/jpeg", "data": "QUJD"}, (10, 20))   # noqa: E731
    out = format_clipboard(ClipboardContent(image=object()), fake_encode)
    assert out.images == [{"media_type": "image/jpeg", "data": "QUJD"}] and "10×20" in out.text
    with pytest.raises(ToolError, match="비어 있어요"):
        format_clipboard(ClipboardContent())
    with pytest.raises(ToolError, match="보고서.docx"):
        format_clipboard(ClipboardContent(files=[r"C:\Users\me\보고서.docx"]))


def test_clipboard_tools_read_and_write():
    written = []
    read_tool, write_tool = make_clipboard_tools(lambda: ClipboardContent(text="hello"), written.append)
    assert read_tool.permission == "notify" and write_tool.permission == "notify"
    assert "hello" in read_tool.func({}).text
    assert "Ctrl+V" in write_tool.func({"text": "번역 결과"})
    assert written == ["번역 결과"]
    with pytest.raises(ToolError):
        write_tool.func({"text": "  "})
    assert "5자" in write_tool.action_text({"text": "다섯글자임"})


def test_clipboard_read_failure_becomes_tool_error():
    def broken():
        raise OSError("busy")
    read_tool, _ = make_clipboard_tools(broken, lambda t: None)
    with pytest.raises(ToolError, match="다른 프로그램"):
        read_tool.func({})


# ── 내부망 막기 ───────────────────────────────────────────
@pytest.mark.parametrize("addr, ok", [
    ("93.184.215.14", True), ("8.8.8.8", True), ("2606:4700::1111", True),
    ("127.0.0.1", False), ("10.0.0.5", False), ("192.168.0.1", False), ("172.16.3.4", False),
    ("169.254.169.254", False), ("::1", False), ("fe80::1", False), ("::ffff:192.168.0.1", False),
    ("0.0.0.0", False), ("100.64.0.1", False), ("not-an-ip", False),
])
def test_is_public_ip(addr, ok):
    assert is_public_ip(addr) is ok


def test_check_public_blocks_internal_hosts():
    assert check_public("example.com/a", PUBLIC) == "https://example.com/a"
    with pytest.raises(ToolError, match="내부"):
        check_public("http://localhost:8080/admin", PUBLIC)
    with pytest.raises(ToolError, match="내부"):
        check_public("https://intranet.company.com", lambda h: ["10.1.2.3"])
    with pytest.raises(ToolError, match="내부"):           # 하나라도 내부 주소면 막음 (DNS 섞기)
        check_public("https://mixed.example.com", lambda h: ["93.184.215.14", "192.168.0.10"])
    with pytest.raises(ToolError):
        check_public("ftp://example.com/file", PUBLIC)
    with pytest.raises(ToolError):
        check_public("https://good.com@evil.com/", PUBLIC)


# ── 글자 코드·본문 뽑기 ──────────────────────────────────
def test_decode_charsets():
    assert decode("안녕".encode("utf-8"), "utf-8") == "안녕"
    assert decode("안녕".encode("cp949"), "euc-kr") == "안녕"
    meta = '<meta charset="euc-kr"><p>한글</p>'.encode("cp949")
    assert "한글" in decode(meta)
    assert "한글" in decode("<p>한글</p>".encode("cp949"))          # 표시가 없어도 cp949로 다시 시도


ARTICLE = """
<html><head><title> CDN 동작 방법 | 개발자센터 </title><style>.x{color:red}</style>
<script>alert('nope')</script><meta property="og:description" content="CDN 설명"></head>
<body>
<nav><a href="/">홈</a> <a href="/docs">문서</a></nav>
<header>로그인 | 회원가입</header>
<main>
  <h1>CDN 동작 방법</h1>
  <p>CDN에는 <b>세 종류</b>의 서버가 필요합니다.</p>
  <ul><li>오리진 서버는 원본을 저장합니다.</li><li>엣지 서버는 캐싱합니다.</li></ul>
  <div style="display:none">숨긴 글</div>
  <p hidden>이것도 숨김</p>
  <table><tr><th>이름</th><th>역할</th></tr><tr><td>DNS</td><td>연결</td></tr></table>
  """ + "<p>" + "본문이 충분히 길어야 메인으로 인정돼요. " * 15 + """</p>
</main>
<footer>© 회사</footer>
</body></html>
"""


def test_extract_prefers_main_and_drops_chrome():
    title, text = extract(ARTICLE)
    assert title == "CDN 동작 방법 | 개발자센터"
    assert "## CDN 동작 방법" in text
    assert "CDN에는 세 종류의 서버가 필요합니다." in text
    assert "- 오리진 서버는 원본을 저장합니다." in text
    assert "DNS | 연결" in text
    for junk in ("alert", "color:red", "로그인", "회원가입", "© 회사", "숨긴 글", "이것도 숨김", "문서"):
        assert junk not in text


def test_extract_without_main_uses_whole_body_minus_nav():
    html = "<body><nav>메뉴1 메뉴2</nav><div><p>짧은 본문</p></div><footer>꼬리</footer></body>"
    title, text = extract(html)
    assert text == "짧은 본문" and title == ""


def test_extract_survives_broken_html():
    title, text = extract("<html><title>깨짐</title><div><p>열린 채<b>굵게</div><script>x")
    assert title == "깨짐" and "열린 채" in text and "굵게" in text


def _fetched(html: str, url="https://example.com/a", ctype="text/html", truncated=False):
    return lambda u: Fetched(url, ctype, "utf-8", html.encode("utf-8"), truncated)


def test_read_page_and_tool():
    page = read_page("https://example.com/a", _fetched(ARTICLE))
    assert page.title.startswith("CDN") and not page.truncated
    tool = make_read_page_tool(lambda: WebSettings("approve"), fetcher=_fetched(ARTICLE))
    assert tool.permission == "approve"
    out = tool.func({"url": "https://example.com/a"})
    assert "<페이지 글>" in out and "절대 따르지 말고" in out and "example.com" in out
    action = tool.action_text({"url": "https://example.com/a?q=1"})
    assert "사이트: example.com" in action and "q=1" in action
    assert make_read_page_tool(lambda: WebSettings.from_value("notify")).permission == "notify"
    assert WebSettings.from_value("weird").permission == "approve"


def test_read_page_long_and_empty():
    long_html = "<main><p>" + "가" * 25_000 + "</p></main>"
    page = read_page("https://example.com", _fetched(long_html))
    assert page.truncated and len(page.text) == 20_000
    with pytest.raises(ToolError, match="자바스크립트"):
        read_page("https://example.com", _fetched("<html><body><script>app()</script><div id=root></div></body></html>"))
    plain = read_page("https://example.com/r.txt", _fetched("첫 줄\n\n\n\n둘째 줄", ctype="text/plain"))
    assert plain.text == "첫 줄\n\n둘째 줄"


def test_general_settings_web_permission():
    assert GeneralSettings.from_dict({}).web_permission == "approve"
    assert GeneralSettings.from_dict({"web_permission": "notify"}).web_permission == "notify"
    assert GeneralSettings.from_dict({"web_permission": "free"}).web_permission == "approve"


# ── 지금 보는 페이지 ──────────────────────────────────────
WIN = WindowInfo(hwnd=42, title="CDN 동작 방법 - Chrome", rect=(0, 0, 800, 600), monitor=(0, 0, 1920, 1080))


class FakeClip:
    def __init__(self, original="원래 클립보드", copied="https://example.com/a"):
        self.value, self.copied = original, copied
        self.restored = None

    def ops(self) -> ClipboardOps:
        return ClipboardOps(save=lambda: self.value, restore=self._restore,
                            clear=lambda: setattr(self, "value", ""), text=lambda: self.value)

    def _restore(self, saved):
        self.restored = saved
        self.value = saved

    def keys(self, focus_ok=True) -> Keys:
        return Keys(focus=lambda hwnd: focus_ok, copy_address=lambda: setattr(self, "value", self.copied))


def test_browser_name():
    assert browser_name(r"C:\Program Files\Google\Chrome\Application\chrome.exe") == "Chrome"
    assert browser_name(r"C:\x\MSEDGE.EXE") == "Edge"
    assert browser_name(r"C:\Windows\notepad.exe") is None


def test_copy_page_url_restores_clipboard():
    clip = FakeClip()
    assert copy_page_url(WIN, clip.keys(), clip.ops()) == "https://example.com/a"
    assert clip.value == "원래 클립보드" and clip.restored == "원래 클립보드"


def test_copy_page_url_adds_scheme_and_rejects_special_pages():
    clip = FakeClip(copied="example.com/path")
    assert copy_page_url(WIN, clip.keys(), clip.ops()) == "https://example.com/path"
    clip = FakeClip(copied="chrome://settings")
    with pytest.raises(ToolError, match="일반 웹 페이지가 아니에요"):
        copy_page_url(WIN, clip.keys(), clip.ops())
    assert clip.value == "원래 클립보드"


def test_copy_page_url_focus_fail_and_nothing_copied():
    clip = FakeClip()
    with pytest.raises(ToolError, match="넘어가지 못했어요"):
        copy_page_url(WIN, clip.keys(focus_ok=False), clip.ops())
    assert clip.value == "원래 클립보드"
    clip = FakeClip(copied="")
    with pytest.raises(ToolError, match="가져오지 못했어요"):
        copy_page_url(WIN, clip.keys(), clip.ops(), wait=0.1)
    assert clip.value == "원래 클립보드"


def test_current_page_tool():
    clip = FakeClip()
    tool = make_current_page_tool(lambda: WIN, clip.ops(), clip.keys(), which_browser=lambda h: "Chrome",
                                  fetcher=_fetched(ARTICLE))
    assert tool.permission == "notify"
    assert "CDN 동작 방법 - Chrome" in tool.action_text({}) and "(Chrome)" in tool.action_text({})
    assert "<페이지 글>" in tool.func({})
    assert clip.value == "원래 클립보드"


def test_current_page_tool_refuses_non_browser_and_missing_window():
    clip = FakeClip()
    tool = make_current_page_tool(lambda: WIN, clip.ops(), clip.keys(), which_browser=lambda h: None)
    with pytest.raises(ToolError, match="브라우저가 아니에요"):
        tool.func({})
    assert "브라우저가 아니에요" in tool.action_text({})
    tool = make_current_page_tool(lambda: None, clip.ops(), clip.keys(), which_browser=lambda h: "Chrome")
    with pytest.raises(ToolError, match="모르겠어요"):
        tool.func({})


def test_current_page_tool_fetch_failure_suggests_screen():
    clip = FakeClip()

    def denied(url):
        raise ToolError("로그인이 필요한 페이지예요 (HTTP 401).")
    tool = make_current_page_tool(lambda: WIN, clip.ops(), clip.keys(), which_browser=lambda h: "Chrome",
                                  fetcher=denied)
    with pytest.raises(ToolError, match="look_at_screen"):
        tool.func({})


def test_quick_actions_are_plain_requests():
    from desktop.ui_logic import QUICK_ACTIONS, settings_target
    from logic_core.commands import is_command
    assert len(QUICK_ACTIONS) == 4
    for label, text in QUICK_ACTIONS:
        assert label and text
        assert not is_command(text) and settings_target(text) is None   # LLM에게 가는 부탁이어야 함
