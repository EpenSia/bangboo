"""클립보드를 대화 스레드에서 쓰게 해 주는 다리.

Qt 클립보드는 화면(GUI) 스레드에서만 만질 수 있다. 도구는 대화 스레드에서 돌기 때문에,
신호로 화면 스레드에 일을 넘기고 끝날 때까지 기다린다 (OwnWindowHider와 같은 방식).
"""

from __future__ import annotations

import io
import threading
from typing import Any, Callable

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QObject, QThread, Signal, Slot
from PySide6.QtWidgets import QApplication

from logic_core.browser import ClipboardOps
from logic_core.clipboard import ClipboardContent
from logic_core.tools import ToolError


class GuiCaller(QObject):
    """call(fn): 화면 스레드에서 fn()을 실행하고 결과를 돌려준다."""
    _job = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._job.connect(self._run)

    def call(self, fn: Callable[[], Any], timeout: float = 3.0) -> Any:
        if QThread.currentThread() == self.thread():
            return fn()
        box: dict = {}
        done = threading.Event()
        self._job.emit((fn, box, done))
        if not done.wait(timeout):
            raise ToolError("클립보드가 응답하지 않아요. 잠시 뒤 다시 해 주세요.")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    @Slot(object)
    def _run(self, job) -> None:
        fn, box, done = job
        try:
            box["value"] = fn()
        except Exception as e:      # 대화 스레드로 넘겨서 거기서 다시 던짐
            box["error"] = e
        finally:
            done.set()


# ── 화면 스레드에서 실행되는 것들 ─────────────────────────
def _qimage_to_pil(qimg):
    from PIL import Image
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    qimg.save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data())))


def _read() -> ClipboardContent:
    cb = QApplication.clipboard()
    md = cb.mimeData()
    if md is None:
        return ClipboardContent()
    files = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []
    text = "" if files else (md.text() if md.hasText() else "")
    image = None
    if not text and not files and md.hasImage():
        qimg = cb.image()
        if not qimg.isNull():
            try:
                image = _qimage_to_pil(qimg)
            except ImportError:
                raise ToolError("그림을 읽으려면 Pillow 패키지가 필요해요 (pip install pillow).")
    return ClipboardContent(text=text, image=image, files=files)


def _snapshot() -> QMimeData | None:
    md = QApplication.clipboard().mimeData()
    if md is None or not md.formats():
        return None
    copy = QMimeData()
    for fmt in md.formats():
        copy.setData(fmt, QByteArray(md.data(fmt)))
    return copy


def _restore(saved: QMimeData | None) -> None:
    cb = QApplication.clipboard()
    if saved is None:
        cb.clear()
    else:
        cb.setMimeData(saved)


class ClipboardBridge:
    def __init__(self, caller: GuiCaller):
        self.caller = caller

    def read(self) -> ClipboardContent:
        return self.caller.call(_read)

    def write(self, text: str) -> None:
        self.caller.call(lambda: QApplication.clipboard().setText(text))

    def ops(self) -> ClipboardOps:
        """'지금 보는 페이지' 주소를 복사해 올 때 잠깐 빌려 쓰기."""
        return ClipboardOps(
            save=lambda: self.caller.call(_snapshot),
            restore=lambda saved: self.caller.call(lambda: _restore(saved)),
            clear=lambda: self.caller.call(lambda: QApplication.clipboard().clear()),
            text=lambda: self.caller.call(lambda: QApplication.clipboard().text()),
        )
