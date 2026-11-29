"""외형(캐릭터 그림) 바꾸기 — Qt와 상관없는 파일 관리 부분.

사용자가 고른 그림은 data/appearance/<감정>.<확장자>로 '복사'해 둔다.
- 원본 파일을 옮기거나 지워도 방부 그림은 그대로 남음
- 기본 그림(assets/character)은 절대 건드리지 않음 → '기본값으로 되돌리기'가 항상 가능
"""

from __future__ import annotations

import shutil
from pathlib import Path

from desktop.ui_logic import CUSTOM_DIR, IMAGE_EXTS
from logic_core.speech import EMOTION_STYLE

EMOTIONS = list(EMOTION_STYLE)          # neutral, happy, excited, sad, angry, confused, sleepy
EMOTION_LABELS = {
    "neutral": "보통", "happy": "기쁨", "excited": "신남", "sad": "슬픔",
    "angry": "화남", "confused": "갸웃", "sleepy": "졸림",
}
MAX_IMAGE_BYTES = 20 * 1024 * 1024      # GIF가 너무 크면 메모리를 많이 씀


class AppearanceError(Exception):
    pass


def check_image_file(path: str | Path) -> Path:
    path = Path(path)
    if not path.is_file():
        raise AppearanceError("파일을 찾을 수 없어요.")
    if path.suffix.lower() not in IMAGE_EXTS:
        raise AppearanceError(f"지원하는 형식은 {', '.join(IMAGE_EXTS)} 이에요.")
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise AppearanceError("파일이 너무 커요 (20MB까지).")
    return path


class AppearanceStore:
    def __init__(self, folder: str | Path = CUSTOM_DIR):
        self.folder = Path(folder)

    def custom_image(self, emotion: str) -> Path | None:
        for ext in IMAGE_EXTS:
            path = self.folder / f"{emotion}{ext}"
            if path.exists():
                return path
        return None

    def set_image(self, emotion: str, source: str | Path) -> Path:
        if emotion not in EMOTIONS:
            raise AppearanceError(f"모르는 감정이에요: {emotion}")
        source = check_image_file(source)
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / f"{emotion}{source.suffix.lower()}"
        if source.resolve() != target.resolve():
            tmp = target.with_name(target.name + ".tmp")
            shutil.copyfile(source, tmp)
            self._remove(emotion)          # 다른 확장자의 예전 그림 정리 (gif → png로 바꿀 때 등)
            tmp.replace(target)
        return target

    def reset(self, emotion: str) -> None:
        self._remove(emotion)

    def reset_all(self) -> None:
        for emotion in EMOTIONS:
            self._remove(emotion)

    def _remove(self, emotion: str) -> None:
        for ext in IMAGE_EXTS:
            path = self.folder / f"{emotion}{ext}"
            if path.exists():
                path.unlink()
