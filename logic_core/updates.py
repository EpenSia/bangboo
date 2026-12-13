"""새 버전 확인: GitHub Releases의 최신 버전과 비교해서, 새 버전이 있으면 한 번 알린다.

- 하루 한 번, 배경 스레드에서 확인한다 (화면이 멈추지 않게).
- 보내는 정보는 없다: 공개 API에서 '최신 릴리스'를 읽기만 한다.
- 자동으로 내려받거나 설치하지 않는다. 주인이 릴리스 페이지에서 직접 받는다.
- 저장소가 비공개이거나 릴리스가 없거나 인터넷이 안 되면 조용히 넘어간다.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable

from logic_core.triggers import Notice
from logic_core.version import REPO, __version__


@dataclass(frozen=True)
class Release:
    version: str
    url: str


def parse_version(text: str) -> tuple[int, ...] | None:
    """'v1.2.3' → (1, 2, 3). 숫자가 없으면 None. '-beta' 같은 꼬리는 무시."""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def is_newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if a is None or b is None:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def fetch_latest_release(repo: str = REPO, timeout: int = 10) -> Release | None:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"bangboo/{__version__}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError):
        return None   # 인터넷 끊김, 비공개 저장소(404), 릴리스 없음 등
    tag, url = data.get("tag_name"), data.get("html_url")
    return Release(str(tag), str(url)) if tag and url else None


class UpdateChecker:
    """하루 한 번 배경에서 최신 릴리스를 확인해 둔다."""

    def __init__(self, fetch: Callable[[], Release | None] = fetch_latest_release):
        self.fetch = fetch
        self.latest: Release | None = None
        self.checked_on: date | None = None
        self._lock = threading.Lock()
        self._running = False     # 확인 중인지. 스레드가 '살아 있는지'로 보면, 일을 끝내고 막 사라지는 순간엔
                                  # 아직 살아 있다고 나와서 다음 날 확인을 건너뛸 수 있음

    def get(self, today: date | None = None) -> Release | None:
        today = today or date.today()
        with self._lock:
            start = self.checked_on != today and not self._running
            if start:
                self._running = True
        if start:
            threading.Thread(target=self._refresh, args=(today,), daemon=True).start()
        return self.latest

    def _refresh(self, today: date) -> None:
        try:
            latest = self.fetch()
        except Exception:
            latest = None
        with self._lock:
            self.latest = latest
            self.checked_on = today
            self._running = False


class UpdateTrigger:
    """새 버전이 나오면 버전마다 한 번 알린다. (설정에서 끌 수 있음)"""

    def __init__(self, checker: UpdateChecker, enabled: Callable[[], bool] = lambda: True,
                 current: str = __version__):
        self.checker = checker
        self.enabled = enabled
        self.current = current

    def check(self, now: datetime) -> list[Notice]:
        if not self.enabled():
            return []
        release = self.checker.get(now.date())
        if release is None or not is_newer(release.version, self.current):
            return []
        return [Notice(
            id=f"update:{release.version}",
            text=(f"새 버전 {release.version}이 나왔어요! (지금은 v{self.current}) "
                  f"릴리스 페이지에서 받을 수 있어요: {release.url}"),
            emotion="excited", priority="info",
        )]
