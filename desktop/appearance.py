"""외형(캐릭터 그림) 바꾸기 — Qt와 상관없는 파일 관리 부분.

사용자가 고른 그림은 data/appearance/<감정>.<확장자>로 '복사'해 둔다.
- 원본 파일을 옮기거나 지워도 방부 그림은 그대로 남음
- 기본 그림(assets/character)은 절대 건드리지 않음 → '기본값으로 되돌리기'가 항상 가능
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from desktop.ui_logic import ASSET_DIR, CUSTOM_DIR, IMAGE_EXTS, find_character_image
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

    # ── 내보내기 (적용된 그림을 다시 내려받기) ──────────────
    def applied_image(self, emotion: str) -> Path | None:
        """지금 화면에 실제로 쓰이는 그림 (내 그림 → 내 '보통' → 기본 그림 순)."""
        return find_character_image(emotion, (self.folder, ASSET_DIR))

    def export_image(self, emotion: str, dest: str | Path) -> Path:
        """적용된 그림을 dest로 복사. 확장자는 원본 형식에 맞춘다 (gif를 .png 이름으로 저장하는 실수 방지)."""
        source = self.applied_image(emotion)
        if source is None:
            raise AppearanceError("내보낼 그림이 없어요.")
        dest = Path(dest)
        if dest.suffix.lower() != source.suffix.lower():
            dest = dest.with_suffix(source.suffix.lower())
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        return dest

    def export_all(self, dest_zip: str | Path) -> list[str]:
        """감정별로 적용된 그림을 zip 하나로. 파일 이름은 '<감정>.<확장자>'라 나중에 그대로 다시 끌어다 놓을 수 있다."""
        dest_zip = Path(dest_zip)
        if dest_zip.suffix.lower() != ".zip":
            dest_zip = dest_zip.with_suffix(".zip")
        names: list[str] = []
        dest_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for emotion in EMOTIONS:
                source = self.applied_image(emotion)
                if source is None:
                    continue
                name = f"{emotion}{source.suffix.lower()}"
                zf.write(source, name)
                names.append(name)
        if not names:
            dest_zip.unlink(missing_ok=True)
            raise AppearanceError("내보낼 그림이 없어요.")
        return names
