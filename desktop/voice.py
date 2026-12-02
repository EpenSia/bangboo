"""말소리 재생: 소리 파일은 배경 스레드에서 만들고, 재생은 화면 스레드에서 (QtMultimedia).

- 새로 말하면 이전 소리는 멈춘다 (말풍선과 소리가 어긋나지 않게).
- 만들기에 실패하면 조용히 넘어가고(말풍선은 그대로) 로그와 last_error에 남긴다.
- 소리를 만드는 데 너무 오래 걸리면(인터넷 음성 등) 말풍선과 어긋나므로 재생하지 않는다.
  만든 소리는 보관돼서 다음번엔 바로 나온다. 일정 알림은 늦어도 재생한다.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from logic_core.logs import get_logger
from logic_core.tts import Request, Synthesizer, TtsError

log = get_logger(__name__)
MAX_DELAY = 2.0      # 말풍선이 뜬 뒤 이보다 늦게 준비된 소리는 버림 (초)


class VoicePlayer(QObject):
    _ready = Signal(int, str)           # (요청 번호, 소리 파일) — 배경 스레드 → 화면 스레드
    _failed = Signal(int, str)
    finished = Signal(bool, str)        # 미리 듣기용: (성공, 오류 메시지)

    def __init__(self, synthesizer: Synthesizer, parent: QObject | None = None):
        super().__init__(parent)
        self.synth = synthesizer
        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.serial = 0
        self.last_error = ""
        self._deadline: float | None = None   # 이 시각이 지나서 준비되면 재생하지 않음
        self._ready.connect(self._play)
        self._failed.connect(self._on_failed)

    def set_volume(self, volume: int) -> None:
        self.audio.setVolume(max(0, min(100, volume)) / 100)

    def speak(self, req: Request | None, late_ok: bool = False) -> None:
        """late_ok: 늦게 준비돼도 재생 (일정 알림, 미리 듣기)."""
        self.stop()
        if req is None:
            return
        self.serial += 1
        serial = self.serial
        self._deadline = None if late_ok else time.monotonic() + MAX_DELAY
        threading.Thread(target=self._make, args=(serial, req), name="bangboo-tts", daemon=True).start()

    def stop(self) -> None:
        self.serial += 1                 # 아직 만들고 있는 소리는 다 만들어져도 재생하지 않음
        self.player.stop()

    def _make(self, serial: int, req: Request) -> None:
        try:
            path = self.synth.synthesize(req)
        except TtsError as e:
            self._failed.emit(serial, str(e))
            return
        except Exception as e:   # 예상 못 한 오류도 방부를 멈추지 않게
            self._failed.emit(serial, f"{type(e).__name__}: {e}")
            return
        self._ready.emit(serial, str(path))

    @Slot(int, str)
    def _play(self, serial: int, path: str) -> None:
        self.last_error = ""
        if serial != self.serial:        # 그 사이에 새 말이 시작됐으면 버림
            return
        if self._deadline is not None and time.monotonic() > self._deadline:
            log.info("목소리가 늦게 준비돼서 이번엔 건너뜀 (다음번엔 바로 나와요)")
            return
        self.player.setSource(QUrl.fromLocalFile(str(Path(path).resolve())))
        self.player.play()
        self.finished.emit(True, "")

    @Slot(int, str)
    def _on_failed(self, serial: int, message: str) -> None:
        if message != self.last_error:   # 같은 오류를 로그에 계속 쌓지 않음
            log.warning("목소리 실패: %s", message)
        self.last_error = message
        self.finished.emit(False, message)
