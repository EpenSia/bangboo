"""API 키 보관함 (BYOK: 사용자가 자기 키를 직접 등록).

- 키 자체는 Windows 자격 증명 관리자(keyring)에 저장한다. 파일에 평문으로 남기지 않음.
- 만료일·등록일·끝 4자리 같은 '비밀이 아닌 정보'만 data/key_info.json에 저장한다.
  (3단계의 'API 키 만료 알림'이 이 정보를 쓴다)
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

SERVICE = "bangboo"
USERNAME = "anthropic_api_key"
KEY_PREFIX = "sk-ant-"


class KeyStoreError(Exception):
    pass


def mask_key(key: str) -> str:
    """화면 표시용: sk-ant-…abcd"""
    return f"{KEY_PREFIX}…{key[-4:]}" if len(key) > 8 else "…"


def check_key_format(key: str) -> str | None:
    """형식이 이상하면 이유를 돌려준다. 괜찮으면 None. (API를 부르기 전 빠른 확인)"""
    key = key.strip()
    if not key:
        return "키를 입력해 주세요."
    if any(c.isspace() for c in key):
        return "키 중간에 공백이나 줄바꿈이 들어갔어요."
    if not key.startswith(KEY_PREFIX):
        return f"Claude API 키는 '{KEY_PREFIX}'로 시작해요."
    if len(key) < 30:
        return "키가 너무 짧아요. 전체를 복사했는지 확인해 주세요."
    return None


@dataclass
class KeyInfo:
    hint: str | None = None          # sk-ant-…abcd
    registered_at: str | None = None  # YYYY-MM-DD
    expires_at: str | None = None     # YYYY-MM-DD, 없으면 만료 없음

    def days_left(self, today: date | None = None) -> int | None:
        if not self.expires_at:
            return None
        today = today or date.today()
        return (date.fromisoformat(self.expires_at) - today).days


class KeyStore:
    def __init__(self, info_path: str | Path = "data/key_info.json", backend=None):
        self.info_path = Path(info_path)
        self._backend = backend   # 테스트에서는 가짜 저장소를 넣음

    @property
    def backend(self):
        if self._backend is None:
            try:
                import keyring
            except ImportError as e:
                raise KeyStoreError("keyring 패키지가 없어요. pip install keyring 으로 설치해 주세요.") from e
            self._backend = keyring
        return self._backend

    # ── 키 ────────────────────────────────────────────────
    def get_key(self) -> str | None:
        try:
            return self.backend.get_password(SERVICE, USERNAME)
        except KeyStoreError:
            raise
        except Exception as e:
            raise KeyStoreError(f"자격 증명 관리자에서 키를 읽지 못했어요 ({e})") from e

    def save_key(self, key: str, expires_at: date | None = None, today: date | None = None) -> KeyInfo:
        key = key.strip()
        problem = check_key_format(key)
        if problem:
            raise KeyStoreError(problem)
        self.backend.set_password(SERVICE, USERNAME, key)
        info = KeyInfo(
            hint=mask_key(key),
            registered_at=(today or date.today()).isoformat(),
            expires_at=expires_at.isoformat() if expires_at else None,
        )
        self._write_info(info)
        return info

    def delete_key(self) -> None:
        try:
            self.backend.delete_password(SERVICE, USERNAME)
        except Exception:
            pass   # 이미 없으면 그냥 넘어감
        if self.info_path.exists():
            self.info_path.unlink()

    # ── 비밀이 아닌 정보 ──────────────────────────────────
    def info(self) -> KeyInfo:
        if not self.info_path.exists():
            return KeyInfo()
        try:
            return KeyInfo(**json.loads(self.info_path.read_text(encoding="utf-8")))
        except (ValueError, TypeError):   # 형식이 깨졌거나 UTF-8이 아님
            return KeyInfo()

    def _write_info(self, info: KeyInfo) -> None:
        self.info_path.parent.mkdir(parents=True, exist_ok=True)
        self.info_path.write_text(json.dumps(asdict(info), ensure_ascii=False, indent=2), encoding="utf-8")


def validate_api_key(key: str) -> tuple[bool, str]:
    """실제로 API에 물어봐서 쓸 수 있는 키인지 확인한다. 토큰을 쓰지 않는 모델 목록 조회를 사용.

    돌려주는 값: (성공 여부, 사용자에게 보여 줄 메시지)"""
    problem = check_key_format(key)
    if problem:
        return False, problem
    from logic_core.imports import heavy_import
    with heavy_import():
        import anthropic

    try:
        anthropic.Anthropic(api_key=key.strip()).models.list(limit=1)
    except anthropic.AuthenticationError:
        return False, "키가 올바르지 않거나 만료됐어요. Console에서 키를 다시 확인해 주세요."
    except anthropic.PermissionDeniedError:
        return False, "이 키로는 API를 쓸 권한이 없어요."
    except anthropic.APIConnectionError:
        return False, "인터넷에 연결하지 못했어요. 연결을 확인하고 다시 시도해 주세요."
    except anthropic.APIStatusError as e:
        return False, f"확인 중 오류가 났어요 (HTTP {e.status_code})."
    return True, "사용할 수 있는 키예요!"


def resolve_api_key(store: KeyStore, environ: dict | None = None) -> tuple[str | None, str]:
    """쓸 키를 정한다. 돌려주는 값: (키, 출처)

    출처: "keystore"(자격 증명 관리자) → "env"(.env, 예전 방식) → "none"(없음)
    keyring을 못 쓰는 상황이어도 .env 키가 있으면 동작하게 한다."""
    import os

    environ = os.environ if environ is None else environ
    try:
        key = store.get_key()
    except KeyStoreError:
        key = None
    if key:
        return key, "keystore"
    env_key = (environ.get("ANTHROPIC_API_KEY") or "").strip()
    if env_key:
        return env_key, "env"
    return None, "none"
