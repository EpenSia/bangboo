"""큰 패키지를 여러 스레드에서 '동시에' 처음 import하지 않게 하는 장치.

방부는 켤 때 여러 일을 배경 스레드로 동시에 시작한다 (문서 색인·의미 검색, 음성 인식 모델, 날씨 …).
그런데 anthropic·fastembed·faster-whisper처럼 같은 하위 패키지(pydantic, huggingface_hub 등)를 쓰는
큰 패키지를 두 스레드가 동시에 처음 import하면, 파이썬이 '반쯤 만들어진 모듈'을 넘겨줘서
  ImportError: cannot import name 'import_string' from partially initialized module 'pydantic...'
처럼 가끔(켤 때마다 다르게) 실패한다.

그래서
1) preload(): 켤 때 배경 스레드를 시작하기 전에, 화면 스레드에서 공통 하위 패키지를 먼저 불러 둔다.
2) heavy_import(): 그 밖의 큰 import는 이 잠금 안에서 한 번에 하나씩 한다.
"""

from __future__ import annotations

import importlib
import threading
from contextlib import contextmanager

_LOCK = threading.RLock()

# 여러 큰 패키지가 함께 쓰는 하위 패키지 (가볍고, 없으면 건너뜀)
PRELOAD = ("pydantic", "anthropic", "httpx", "huggingface_hub")


@contextmanager
def heavy_import():
    with _LOCK:
        yield


def preload(names=PRELOAD, log=None) -> list[str]:
    """먼저 불러 둔 패키지 이름 목록. 설치되지 않은 것은 조용히 건너뜀."""
    loaded = []
    with _LOCK:
        for name in names:
            try:
                importlib.import_module(name)
                loaded.append(name)
            except ImportError:
                continue
            except Exception as e:        # 패키지 자체가 깨졌어도 방부는 켜지게 (그 기능만 나중에 오류)
                if log:
                    log(f"미리 불러오기 실패: {name} ({type(e).__name__}: {e})")
    return loaded
