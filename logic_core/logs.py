"""로그 파일: data/logs/bangboo.log (1MB씩 최대 5개 돌려 쓰기).

.exe로 실행하면 콘솔 창이 없어서, 문제가 생겼을 때 원인을 알 수 있는 곳이 로그뿐이다.

개인정보 원칙: 주인이 한 말, 방부의 대답, API 키, 문서 내용은 로그에 쓰지 않는다.
'무슨 일이 있었는지'(도구 이름, 성공·실패, 오류 종류)만 남긴다.
"""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "bangboo"
_KEY_PATTERN = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")


class RedactKeys(logging.Filter):
    """혹시라도 오류 메시지에 API 키가 섞여 들어오면 가린다."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _redact(record.msg)
        if isinstance(record.args, dict):
            record.args = {k: _redact(v) for k, v in record.args.items()}
        elif record.args:
            record.args = tuple(_redact(a) for a in record.args)
        return True


def _redact(value):
    """글자만 가린다. 숫자는 그대로 둬야 '%d', '%.2f' 형식이 깨지지 않는다.
    오류 객체 등 다른 값은 글자로 바꿨을 때 키가 들어 있을 때만 가린 글자로 바꾼다."""
    if isinstance(value, (int, float)) or value is None:
        return value
    text = str(value)
    if isinstance(value, str) or _KEY_PATTERN.search(text):
        return _KEY_PATTERN.sub("sk-ant-***", text)
    return value


def get_logger(name: str | None = None) -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME)


def setup_logging(log_dir: str | Path = "data/logs", level: int = logging.INFO, console: bool = False) -> Path:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "bangboo.log"
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    for h in list(logger.handlers):   # 여러 번 불려도 핸들러가 겹치지 않게
        logger.removeHandler(h)
        h.close()
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    handler.addFilter(RedactKeys())
    logger.addHandler(handler)
    if console:
        stream = logging.StreamHandler()
        stream.addFilter(RedactKeys())
        logger.addHandler(stream)
    logger.propagate = False

    def excepthook(exc_type, exc, tb):   # 잡지 못한 오류도 로그에 남김
        logger.critical("처리하지 못한 오류", exc_info=(exc_type, exc, tb))
        if sys.__stderr__ is not None:   # .exe(창 모드)에는 콘솔이 없음
            sys.__excepthook__(exc_type, exc, tb)
    sys.excepthook = excepthook
    return path
