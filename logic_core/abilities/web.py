"""웹 능력: 검색하기, 즐겨찾기 사이트 열기, 그 밖의 주소 열기.

안전 원칙
- LLM이 주소를 '추측'하면 틀리거나 피싱 사이트일 수 있다.
  → 검색은 정해진 검색 엔진 주소로만, 사이트는 등록된 즐겨찾기로만 연다. (알림 후 실행)
  → 목록에 없는 주소는 도메인을 보여 주고 허락을 받아야 연다. (승인 필수)
- http/https 주소만 연다. 'user@host' 꼴처럼 주소를 속이는 형태는 막는다.
"""

from __future__ import annotations

import subprocess
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Callable

from logic_core.abilities.apps import _normalize
from logic_core.tools import Tool, ToolError

SEARCH_ENGINES = {
    "naver": ("네이버", "https://search.naver.com/search.naver?query={q}"),
    "google": ("구글", "https://www.google.com/search?q={q}"),
    "youtube": ("유튜브", "https://www.youtube.com/results?search_query={q}"),
    "daum": ("다음", "https://search.daum.net/search?q={q}"),
}
DEFAULT_ENGINE = "naver"

DEFAULT_BOOKMARKS = {
    "네이버": {"url": "https://www.naver.com", "aliases": ["naver"]},
    "카카오맵": {"url": "https://map.kakao.com", "aliases": ["카카오 지도", "카카오맵 페이지"]},
    "네이버 지도": {"url": "https://map.naver.com", "aliases": ["네이버맵"]},
    "유튜브": {"url": "https://www.youtube.com", "aliases": ["youtube"]},
}

Opener = Callable[[str], None]


# ── 주소 검사 ─────────────────────────────────────────────
def check_url(url: str) -> str:
    """열어도 되는 주소인지 검사하고, 정리된 주소를 돌려준다. 문제가 있으면 ToolError."""
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url            # 'map.kakao.com'처럼 들어와도 열 수 있게
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ToolError("http나 https 주소만 열 수 있어요.")
    if not parts.hostname or "." not in parts.hostname:
        raise ToolError("주소 형식이 올바르지 않아요.")
    if "@" in parts.netloc:
        raise ToolError("주소에 '@'가 들어간 형태는 진짜 사이트를 속이는 데 쓰일 수 있어서 열지 않아요.")
    if any(c.isspace() for c in url):
        raise ToolError("주소 안에 공백이 있어요.")
    return url


def domain_of(url: str) -> str:
    return urllib.parse.urlsplit(url).hostname or url


def build_search_url(query: str, engine: str = DEFAULT_ENGINE) -> str:
    query = query.strip()
    if not query:
        raise ToolError("검색어를 알려 주세요.")
    if engine not in SEARCH_ENGINES:
        raise ToolError(f"모르는 검색 엔진이에요: {engine}")
    return SEARCH_ENGINES[engine][1].format(q=urllib.parse.quote(query))


# ── 브라우저로 열기 ───────────────────────────────────────
def make_opener(browser_path: str = "") -> Opener:
    """브라우저를 정해 두면 그 브라우저로, 아니면 기본 브라우저로 연다."""
    path = browser_path.strip()
    if path and Path(path).suffix.lower() == ".exe":
        def open_with_browser(url: str) -> None:
            subprocess.Popen([path, url])   # 주소를 인자로 넘김 (셸을 거치지 않음)
        return open_with_browser

    def open_default(url: str) -> None:
        if not webbrowser.open(url):
            raise ToolError("브라우저를 열지 못했어요.")
    return open_default


def browser_path_for(browser_app: str, apps: dict) -> str:
    """설정의 '브라우저'(등록된 앱 이름)를 실행 파일 경로로 바꾼다. 없거나 .exe가 아니면 ""(기본 브라우저)."""
    info = apps.get(browser_app or "")
    path = (info or {}).get("path", "")
    return path if Path(path).suffix.lower() == ".exe" else ""


# ── 도구 ──────────────────────────────────────────────────
def make_search_tool(opener: Opener) -> Tool:
    engines = ", ".join(f"{k}({v[0]})" for k, v in SEARCH_ENGINES.items())

    def run(args: dict) -> str:
        engine = args.get("engine") or DEFAULT_ENGINE
        url = build_search_url(str(args.get("query", "")), engine)
        opener(url)
        return f"{SEARCH_ENGINES[engine][0]}에서 '{args['query']}' 검색 결과를 열었어요."

    return Tool(
        name="search_web",
        description=(
            "브라우저에서 검색 결과 페이지를 화면에 띄운다 (내용은 읽지 못함). 주인이 검색 화면을 직접 보고 싶어 할 때만 쓴다. "
            "정보를 찾아서 대답해야 하면 web_search 도구를 쓴다. "
            f"엔진: {engines}. 주인이 엔진을 말하지 않으면 naver."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "검색어"},
                "engine": {"type": "string", "enum": list(SEARCH_ENGINES)},
            },
            "required": ["query"],
        },
        func=run,
        permission="notify",
        describe_action=lambda a: f"{SEARCH_ENGINES.get(a.get('engine') or DEFAULT_ENGINE, ('검색',))[0]}에서 "
                                  f"'{a.get('query', '')}'을(를) 검색할게요.",
    )


def resolve_bookmark(name: str, bookmarks: dict) -> str | None:
    key = _normalize(name)
    for site, info in bookmarks.items():
        if any(_normalize(n) == key for n in [site, *info.get("aliases", [])]):
            return site
    return None


def make_open_site_tool(bookmarks: dict, opener: Opener) -> Tool | None:
    sites = {k: v for k, v in bookmarks.items() if (v.get("url") or "").strip()}
    if not sites:
        return None
    listing = "; ".join(
        f"{k} (별칭: {', '.join(v['aliases'])})" if v.get("aliases") else k for k, v in sites.items()
    )

    def run(args: dict) -> str:
        site = resolve_bookmark(str(args.get("site", "")), sites)
        if site is None:
            raise ToolError(f"'{args.get('site')}'은(는) 즐겨찾기에 없어요. 등록된 사이트: {', '.join(sites)}")
        opener(check_url(sites[site]["url"]))
        return f"'{site}'을(를) 열었어요."

    return Tool(
        name="open_site",
        description=f"주인이 즐겨찾기에 등록한 사이트를 브라우저로 연다. 등록된 사이트: {listing}",
        input_schema={
            "type": "object",
            "properties": {"site": {"type": "string", "enum": list(sites)}},
            "required": ["site"],
        },
        func=run,
        permission="notify",
        describe_action=lambda a: f"'{resolve_bookmark(str(a.get('site', '')), sites) or a.get('site')}' 사이트를 열게요.",
    )


def make_open_url_tool(opener: Opener) -> Tool:
    def run(args: dict) -> str:
        url = check_url(str(args.get("url", "")))
        opener(url)
        return f"{domain_of(url)} 페이지를 열었어요."

    def describe(args: dict) -> str:
        try:
            url = check_url(str(args.get("url", "")))
        except ToolError as e:
            return f"주소를 열려고 했지만 문제가 있어요: {e}"
        return f"즐겨찾기에 없는 사이트예요.\n사이트: {domain_of(url)}\n주소: {url}\n이 주소를 열게요."

    return Tool(
        name="open_url",
        description=(
            "즐겨찾기에 없는 웹 주소를 연다. 주인이 정확한 주소를 말했거나, 아주 잘 알려진 공식 사이트일 때만 쓴다. "
            "열기 전에 주인의 허락을 받는다. 즐겨찾기에 있는 사이트는 open_site를 쓴다."
        ),
        input_schema={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "https://로 시작하는 주소"}},
            "required": ["url"],
        },
        func=run,
        permission="approve",
        describe_action=describe,
    )


# ── 검색 범위 정하기 ("잡코리아, 사람인에서 찾아줘") ─────────
MAX_SCOPE_SITES = 5
Confirmer = Callable[[list[dict]], "list[str] | None"]


class SearchScope:
    """이번 대답에서 웹 검색을 할 사이트(도메인). 대답이 끝나면 비운다 (다음 질문엔 안 남음)."""

    def __init__(self):
        self.domains: list[str] = []
        self.unreachable: set[str] = set()   # AI 검색 접근을 막아 둔 사이트 (켜 있는 동안 기억, 다시 시도 안 함)

    def reset(self) -> None:
        self.domains = []

    def mark_unreachable(self, domains: list[str]) -> None:
        """검색 API가 '이 사이트는 접근할 수 없다'고 거절한 도메인을 범위에서 빼고 기억한다."""
        self.unreachable.update(domains)
        self.domains = [d for d in self.domains if d not in self.unreachable]


def scope_domain(url: str) -> str:
    """주소 → 검색 범위에 넣을 도메인 (www. 빼고). 문제가 있으면 ToolError."""
    host = (urllib.parse.urlsplit(check_url(url)).hostname or "").lower()
    return host.removeprefix("www.")


def make_limit_sites_tool(scope: SearchScope, confirm: Confirmer, enabled: Callable[[], bool]) -> Tool:
    def run(args: dict) -> str:
        if not enabled():
            raise ToolError("인터넷 검색이 꺼져 있어서 사이트를 정해도 찾을 수 없어요. (설정 > 일반 > 인터넷 검색)")
        proposals = []
        for site in (args.get("sites") or [])[:MAX_SCOPE_SITES]:
            name, url = str(site.get("name", "")).strip(), str(site.get("url", "")).strip()
            if url and "://" not in url:
                url = "https://" + url
            if name or url:
                proposals.append({"name": name or url, "url": url})
        if not proposals:
            raise ToolError("어느 사이트인지 알려 주세요.")
        confirmed = confirm(proposals)      # 주인이 확인하거나 주소를 고친다
        if confirmed is None:
            return "주인이 사이트 지정을 취소했어요. 검색하지 말고, 어떻게 찾을지 주인에게 물어보세요."
        domains: list[str] = []
        for url in confirmed:
            try:
                d = scope_domain(url)
            except ToolError:
                continue
            if d and d not in domains:
                domains.append(d)
        if not domains:
            return "확인된 사이트 주소가 없어요. 검색하지 말고 주인에게 사이트 주소를 물어보세요."
        blocked = [d for d in domains if d in scope.unreachable]
        domains = [d for d in domains if d not in scope.unreachable]
        note = (f" 단, {', '.join(blocked)}은(는) 사이트 정책상 AI 검색을 막아 두어서 범위에서 뺐어요. "
                f"주인에게는 '{blocked[0]}은(는) AI 검색이 막혀 있어서 뺐어요'처럼 사이트 쪽 정책이라고 알려요 "
                "('읽을 수 없다', '못 한다'처럼 방부가 못 하는 것처럼 말하지 않아요).") if blocked else ""
        if not domains:
            return (f"{', '.join(blocked)}은(는) 사이트 정책상 AI 검색을 막아 둔 곳이에요. web_search를 쓰지 말고, "
                    f"주인에게 '{blocked[0]}은(는) AI 검색이 막혀 있어서 그 안에서는 찾지 않았어요'처럼 사이트 쪽 정책이라고 알린 뒤, "
                    "다른 사이트로 찾을지 브라우저에 검색 화면을 띄울지(search_web) 물어보세요. "
                    "'읽을 수 없다', '못 한다'처럼 방부가 못 하는 것처럼 말하지 않아요.")
        scope.domains = domains
        return (f"검색 범위를 {', '.join(domains)}(으)로 정했어요. 이제 web_search로 찾으면 이 사이트 안에서만 찾아요. "
                "이 범위는 이번 대답에만 적용돼요. 그 사이트에 정보가 없으면 없다고 말해요." + note)

    return Tool(
        name="limit_search_sites",
        description=(
            "주인이 특정 사이트(들)를 기준으로 찾아 달라고 할 때만, web_search 전에 쓴다. 예: '잡코리아, 사람인에서 삼성전자 찾아줘'. "
            "사이트 이름과 공식 주소(https://...)를 넘기면 주인이 확인하거나 고친 뒤, 이번 대답의 검색이 그 사이트로 제한된다. "
            "주소를 정확히 모르면 가장 그럴듯한 공식 주소를 넣는다 (주인이 고칠 수 있음). 사이트를 말하지 않았으면 쓰지 않는다."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "sites": {
                    "type": "array", "maxItems": MAX_SCOPE_SITES,
                    "items": {"type": "object", "properties": {
                        "name": {"type": "string", "description": "사이트 이름 (예: 잡코리아)"},
                        "url": {"type": "string", "description": "공식 주소 (예: https://www.jobkorea.co.kr/)"},
                    }, "required": ["name", "url"]},
                },
            },
            "required": ["sites"],
        },
        func=run,
        permission="free",   # 확인 창은 도구 안에서 띄운다 (고칠 수 있는 확인 창)
    )


# ── 즐겨찾기 등록 검사 (설정 창 '웹·문서' 탭) ─────────────
MAX_SITE_NAME_LEN = 20


def validate_bookmark(name: str, url: str, aliases: list[str], bookmarks: dict, editing: str | None = None) -> str | None:
    """문제가 있으면 이유를, 괜찮으면 None."""
    name = name.strip()
    if not name:
        return "사이트 이름을 넣어 주세요."
    if len(name) > MAX_SITE_NAME_LEN:
        return f"사이트 이름은 {MAX_SITE_NAME_LEN}글자까지 넣을 수 있어요."
    taken = {}
    for other, info in bookmarks.items():
        if other == editing:
            continue
        for word in [other, *info.get("aliases", [])]:
            taken[_normalize(word)] = other
    for word in [name, *aliases]:
        if _normalize(word) in taken:
            return f"'{word}'은(는) 이미 '{taken[_normalize(word)]}' 사이트에서 쓰고 있어요."
    try:
        check_url(url)
    except ToolError as e:
        return str(e)
    return None
