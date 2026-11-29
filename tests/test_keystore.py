from datetime import date

import pytest

from logic_core.keystore import (
    SERVICE, USERNAME, KeyInfo, KeyStore, KeyStoreError, check_key_format, mask_key, resolve_api_key,
)

GOOD_KEY = "sk-ant-api03-" + "x" * 40 + "abcd"


class FakeKeyring:
    """keyring 모듈 대신 쓰는 메모리 저장소."""

    def __init__(self):
        self.data = {}

    def get_password(self, service, user):
        return self.data.get((service, user))

    def set_password(self, service, user, value):
        self.data[(service, user)] = value

    def delete_password(self, service, user):
        del self.data[(service, user)]


class BrokenKeyring:
    def get_password(self, service, user):
        raise RuntimeError("자격 증명 관리자 오류")


def make_store(tmp_path, backend=None):
    return KeyStore(info_path=tmp_path / "key_info.json", backend=backend or FakeKeyring())


def test_mask_key_shows_only_last_four():
    assert mask_key(GOOD_KEY) == "sk-ant-…abcd"
    assert "x" not in mask_key(GOOD_KEY)


@pytest.mark.parametrize("key, problem", [
    ("", "입력"),
    ("sk-ant-api03 abc" + "x" * 30, "공백"),
    ("sk-proj-" + "x" * 40, "sk-ant-"),
    ("sk-ant-short", "짧아요"),
])
def test_check_key_format_problems(key, problem):
    assert problem in check_key_format(key)


def test_check_key_format_ok():
    assert check_key_format(GOOD_KEY) is None
    assert check_key_format(f"  {GOOD_KEY}\n") is None   # 앞뒤 공백은 괜찮음 (복사하다 흔히 붙음)


def test_save_get_and_info(tmp_path):
    store = make_store(tmp_path)
    info = store.save_key(f" {GOOD_KEY} ", expires_at=date(2026, 12, 31), today=date(2026, 11, 30))
    assert store.get_key() == GOOD_KEY
    assert info == KeyInfo(hint="sk-ant-…abcd", registered_at="2026-11-30", expires_at="2026-12-31")
    assert store.info() == info


def test_key_is_not_written_to_info_file(tmp_path):
    store = make_store(tmp_path)
    store.save_key(GOOD_KEY)
    assert GOOD_KEY not in (tmp_path / "key_info.json").read_text(encoding="utf-8")


def test_save_rejects_bad_format(tmp_path):
    store = make_store(tmp_path)
    with pytest.raises(KeyStoreError):
        store.save_key("not-a-key")
    assert store.get_key() is None


def test_delete_key(tmp_path):
    backend = FakeKeyring()
    store = make_store(tmp_path, backend)
    store.save_key(GOOD_KEY)
    store.delete_key()
    assert store.get_key() is None
    assert store.info() == KeyInfo()
    store.delete_key()   # 두 번 지워도 오류 없음


def test_days_left():
    info = KeyInfo(expires_at="2026-12-07")
    assert info.days_left(date(2026, 11, 30)) == 7
    assert info.days_left(date(2026, 12, 8)) == -1
    assert KeyInfo().days_left() is None


def test_broken_info_file(tmp_path):
    (tmp_path / "key_info.json").write_bytes("{깨짐".encode("cp949"))   # 깨진 + UTF-8 아님(메모장 ANSI)
    assert make_store(tmp_path).info() == KeyInfo()


def test_backend_error_is_wrapped(tmp_path):
    with pytest.raises(KeyStoreError):
        make_store(tmp_path, BrokenKeyring()).get_key()


# ── 어떤 키를 쓸지 ────────────────────────────────────────
def test_resolve_prefers_keystore(tmp_path):
    store = make_store(tmp_path)
    store.save_key(GOOD_KEY)
    assert resolve_api_key(store, {"ANTHROPIC_API_KEY": "sk-ant-env"}) == (GOOD_KEY, "keystore")


def test_resolve_falls_back_to_env(tmp_path):
    assert resolve_api_key(make_store(tmp_path), {"ANTHROPIC_API_KEY": " sk-ant-env "}) == ("sk-ant-env", "env")


def test_resolve_env_when_keyring_broken(tmp_path):
    store = make_store(tmp_path, BrokenKeyring())
    assert resolve_api_key(store, {"ANTHROPIC_API_KEY": "sk-ant-env"}) == ("sk-ant-env", "env")


def test_resolve_none(tmp_path):
    assert resolve_api_key(make_store(tmp_path), {}) == (None, "none")


def test_uses_fixed_service_name(tmp_path):
    backend = FakeKeyring()
    make_store(tmp_path, backend).save_key(GOOD_KEY)
    assert (SERVICE, USERNAME) in backend.data
