"""API 오류 설명 테스트. 실제 SDK 오류 문자열 모양을 그대로 넣어 본다."""

import pytest

from logic_core.errors import describe_error

CREDIT = ("BadRequestError: Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', "
          "'message': 'Your credit balance is too low to access the Anthropic API. "
          "Please go to Plans & Billing to upgrade or purchase credits.'}}")


@pytest.mark.parametrize("text, kind, opens", [
    (CREDIT, "credit", False),   # 키를 바꿔도 소용없으므로 API 키 탭을 열지 않음
    ("AuthenticationError: Error code: 401 - {'error': {'type': 'authentication_error'}}", "auth", True),
    ("MissingApiKey: API 키가 아직 없어요.", "missing_key", True),
    ("PermissionDeniedError: Error code: 403 - {}", "permission", True),
    ("RateLimitError: Error code: 429 - {'error': {'type': 'rate_limit_error'}}", "rate_limit", False),
    ("InternalServerError: Error code: 529 - {'error': {'type': 'overloaded_error', 'message': 'Overloaded'}}",
     "overloaded", False),
    ("OverloadedError: Error code: 529 - {}", "overloaded", False),
    ("NotFoundError: Error code: 404 - {'error': {'message': 'model: claude-x'}}", "model", False),
    ("APIConnectionError: Connection error.", "connection", False),
    ("APITimeoutError: Request timed out.", "connection", False),
    ("InternalServerError: Error code: 500 - {}", "server", False),
    ("ValueError: 이상한 오류", "unknown", False),
])
def test_describe_error(text, kind, opens):
    info = describe_error(text)
    assert info.kind == kind
    assert info.open_api_settings is opens
    assert info.subtitle


def test_credit_message_explains_keys_share_balance():
    sub = describe_error(CREDIT).subtitle
    assert "키를 바꿔도 소용없어요" in sub and "Billing" in sub


def test_unknown_error_is_truncated():
    assert len(describe_error("X: " + "가" * 500).subtitle) < 200
