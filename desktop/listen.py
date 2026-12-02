"""마이크 듣기 (Qt): 마이크 → 소리 감지 → (배경 스레드) Whisper → heard(글자).

- 방부가 말하는 동안(목소리 재생 중)에는 듣지 않는다 → 자기 목소리를 명령으로 착각하지 않게.
- 받아쓰기가 밀리면(긴 소리가 연달아) 오래된 것부터 버린다 → 늦은 명령이 갑자기 실행되지 않게.
- 녹음 파일은 남기지 않는다. 소리는 메모리에서 글자로 바꾸고 바로 버린다.
"""

from __future__ import annotations

import queue
import threading
import time
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices

from logic_core.listen import ListenError, SpeechDetector, WhisperTranscriber, to_mono16k
from logic_core.logs import get_logger

log = get_logger(__name__)
MIC_RETRIES = 6          # 켜자마자 마이크가 안 보이면 2초 간격으로 다시 (약 12초)
MIC_RETRY_MS = 2000

_FORMATS = {
    QAudioFormat.SampleFormat.Int16: "int16",
    QAudioFormat.SampleFormat.Int32: "int32",
    QAudioFormat.SampleFormat.Float: "float",
    QAudioFormat.SampleFormat.UInt8: "uint8",
}


class MicListener(QObject):
    heard = Signal(str)           # 받아쓴 글자 (호출어 확인 전)
    status = Signal(str)          # 사람이 읽는 상태 ("듣는 중", "모델 준비 중" …)
    failed = Signal(str)          # 오류 (듣기를 멈춤)
    activity = Signal(str)        # 설정 탭 '방금 들은 말' 칸용 진행 상황 (말소리 감지 → 받아쓰는 중 → 결과)
    _text = Signal(str)
    _state = Signal(str, bool)    # (메시지, 오류인지) — 배경 스레드 → 화면 스레드
    _activity = Signal(str)

    def __init__(self, transcriber: WhisperTranscriber, hint: Callable[[], str],
                 gate: Callable[[], bool] = lambda: True, sensitivity: int = 50, parent=None):
        super().__init__(parent)
        self.transcriber = transcriber
        self.hint = hint                  # Whisper에게 줄 예시 문장 (호출어)
        self.gate = gate                  # False면 이번 말은 받아쓰지 않음 (전체 화면 등)
        self.detector = SpeechDetector(sensitivity)
        self.source: QAudioSource | None = None
        self.io = None
        self.fmt: tuple[int, int, str] | None = None
        self.muted_until = 0.0
        self.running = False
        self._jobs: queue.Queue[bytes | None] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._text.connect(self.heard)
        self._activity.connect(self.activity)
        self._was_speaking = False
        self._retries = 0
        self._wanted = False               # 켜 달라고 했는지 (마이크가 나중에 꽂혀도 시작하려고)
        self._devices: QMediaDevices | None = None
        self._state.connect(self._on_state)

    # ── 켜고 끄기 ──
    def start(self) -> None:
        if self.running:
            return
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            # Windows '기본 입력 장치'가 비어 있어도 연결된 마이크가 있으면 그걸 씀
            inputs = [d for d in QMediaDevices.audioInputs() if not d.isNull()]
            if inputs:
                device = inputs[0]
                log.info("기본 마이크가 없어서 '%s'을(를) 씀 (보이는 마이크: %s)",
                         device.description(), ", ".join(d.description() for d in inputs))
        if device.isNull():
            # 방부가 막 켜졌을 때는 Windows가 아직 마이크 목록을 다 알려 주지 않았을 수 있음 → 잠시 뒤 다시,
            # 그래도 없으면 마이크가 꽂히는 순간(목록이 바뀌면) 시작
            if self._retries < MIC_RETRIES:
                self._retries += 1
                self.status.emit("마이크를 찾는 중이에요…")
                QTimer.singleShot(MIC_RETRY_MS, self._retry_start)
                return
            self._watch_devices()
            log.info("보이는 마이크가 하나도 없음 (Windows 소리 설정 → 입력 장치를 확인)")
            self.failed.emit("마이크를 찾지 못했어요. Windows 소리 설정에서 입력 장치를 확인해 주세요. "
                             "마이크가 연결되면 바로 듣기 시작할게요.")
            return
        self._retries = 0
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt = device.preferredFormat()    # 보통 48kHz — 받은 뒤 16kHz 모노로 바꿈
        kind = _FORMATS.get(fmt.sampleFormat())
        if kind is None:
            self.failed.emit("이 마이크의 소리 형식을 지원하지 않아요.")
            return
        self.fmt = (fmt.sampleRate(), fmt.channelCount(), kind)
        self.source = QAudioSource(device, fmt, self)
        self.io = self.source.start()
        if self.io is None:
            self.failed.emit("마이크를 열지 못했어요. Windows 설정 → 개인 정보 → 마이크에서 "
                             "'데스크톱 앱이 마이크에 액세스하도록 허용'을 켜 주세요.")
            self.source = None
            return
        self.io.readyRead.connect(self._read)
        self.running = True
        self.detector.reset()
        self._worker = threading.Thread(target=self._work, name="bangboo-listen", daemon=True)
        self._worker.start()
        log.info("음성 명령 듣기 시작 (%s, %dHz %dch %s)", device.description(), *self.fmt)
        self.status.emit("음성 인식 모델을 준비하고 있어요…" if not self.transcriber.ready else "듣고 있어요")

    def _retry_start(self) -> None:
        if self._wanted and not self.running:
            self.start()

    def _watch_devices(self) -> None:
        if self._devices is None:
            self._devices = QMediaDevices(self)
            self._devices.audioInputsChanged.connect(self._on_devices_changed)

    @Slot()
    def _on_devices_changed(self) -> None:
        if self._wanted and not self.running and (not QMediaDevices.defaultAudioInput().isNull()
                                                  or QMediaDevices.audioInputs()):
            log.info("마이크가 연결돼서 듣기 시작")
            self._retries = 0
            self.start()

    def request_start(self) -> None:
        """켜 달라는 요청: 마이크가 아직 없으면 생길 때까지 기다렸다가 시작."""
        self._wanted = True
        self._retries = 0
        self.start()

    def stop(self) -> None:
        self._wanted = False
        if not self.running:
            return
        self.running = False
        if self.source is not None:
            self.source.stop()
            self.source.deleteLater()
        self.source = self.io = None
        self._jobs.put(None)          # 배경 스레드 끝내기
        self.status.emit("꺼져 있어요")

    def set_sensitivity(self, value: int) -> None:
        self.detector.set_sensitivity(value)

    def mute_for(self, seconds: float) -> None:
        """방부가 말하는 동안 듣지 않기 (끝난 뒤 잠깐 더)."""
        self.muted_until = max(self.muted_until, time.monotonic() + seconds)
        self.detector.reset()

    @property
    def level(self) -> float:
        return self.detector.level

    # ── 마이크에서 읽기 (화면 스레드, 아주 가벼움) ──
    @Slot()
    def _read(self) -> None:
        if self.io is None:
            return
        data = bytes(self.io.readAll().data())
        if not data or time.monotonic() < self.muted_until:
            return
        pcm = to_mono16k(data, *self.fmt)
        utterances = self.detector.feed(pcm)
        if self.detector.in_speech and not self._was_speaking:
            self.activity.emit("🎙 말소리 감지 — 듣는 중…")
        self._was_speaking = self.detector.in_speech
        for utterance in utterances:
            if not self.gate():
                self.activity.emit("(전체 화면이라 받아쓰지 않았어요)")
                continue
            self.activity.emit(f"⏳ 받아쓰는 중… ({len(utterance) / 32000:.1f}초 분량)")
            if self._jobs.qsize() >= 2:       # 밀렸으면 오래된 것 버림
                try:
                    self._jobs.get_nowait()
                except queue.Empty:
                    pass
            self._jobs.put(utterance)

    # ── 받아쓰기 (배경 스레드) ──
    def _work(self) -> None:
        try:
            if not self.transcriber.ready:
                self.transcriber.load()       # 처음엔 모델 내려받기 (몇 분 걸릴 수 있음)
                self._state.emit("듣고 있어요", False)
        except ListenError as e:
            self._state.emit(str(e), True)
            return
        while True:
            job = self._jobs.get()
            if job is None or not self.running:
                return
            started = time.monotonic()
            try:
                text = self.transcriber.transcribe(job, self.hint())
            except Exception as e:   # 받아쓰기 한 번 실패는 넘어감
                log.warning("받아쓰기 실패: %s: %s", type(e).__name__, e)
                self._activity.emit(f"⚠ 받아쓰기 실패 ({type(e).__name__})")
                continue
            # 무슨 말인지는 로그에 남기지 않음 (길이·시간만)
            log.info("받아쓰기: 소리 %.1f초 → %.1f초 걸림, %d글자",
                     len(job) / 32000, time.monotonic() - started, len(text))
            if text:
                self._text.emit(text)
            else:
                self._activity.emit("(알아듣지 못했어요 — 너무 작거나 짧았을 수 있어요)")

    @Slot(str, bool)
    def _on_state(self, message: str, error: bool) -> None:
        if error:
            self.stop()
            self.failed.emit(message)
        else:
            self.status.emit(message)
