"""API 오류를 방부가 알아듣기 쉽게 설명하기.

작업자는 오류를 "오류이름: 원문 메시지" 형태의 문자열로 넘긴다.
(예: "BadRequestError: Error code: 400 - {... 'Your credit balance is too low ...'}")
오류 이름과 원문을 함께 보고 종류를 정한다. anthropic 패키지 없이도 동작하도록 문자열로만 판단한다.
"""

from __future__ import annotations

from dataclasses import dataclass

CONSOLE_URL = "https://platform.claude.com"


@dataclass(frozen=True)
class ApiErrorInfo:
    kind: str              # credit / auth / missing_key / rate_limit / overloaded / connection / model / permission / unknown
    subtitle: str          # 방부가 할 말
    emotion: str
    open_api_settings: bool = False   # 설정 창의 API 키 탭을 열지


def describe_error(text: str) -> ApiErrorInfo:
    name = text.split(":", 1)[0].strip()
    low = text.lower()

    if name == "MissingApiKey":
        return ApiErrorInfo("missing_key", "아직 API 키가 없어서 대답할 수 없어요. 설정 창을 열어 둘게요!",
                            "confused", open_api_settings=True)

    # 크레딧 부족은 400(BadRequest)으로 오지만, 키 문제가 아니라 '조직의 잔액' 문제
    if "credit balance" in low or "purchase credits" in low:
        return ApiErrorInfo(
            "credit",
            "API 크레딧이 다 떨어졌어요. 크레딧은 키가 아니라 계정에 충전되는 거라서 키를 바꿔도 소용없어요. "
            f"Console({CONSOLE_URL})의 Billing에서 충전해 주세요.",
            "sad",
        )

    if name == "AuthenticationError" or "error code: 401" in low:
        return ApiErrorInfo("auth", "API 키가 만료됐거나 올바르지 않대요. 설정 창에서 새 키를 넣어 주세요.",
                            "sad", open_api_settings=True)

    if name == "PermissionDeniedError" or "error code: 403" in low:
        return ApiErrorInfo("permission", "이 API 키로는 할 수 없는 요청이래요. 키의 권한이나 워크스페이스를 확인해 주세요.",
                            "confused", open_api_settings=True)

    if name == "RateLimitError" or "error code: 429" in low:
        return ApiErrorInfo("rate_limit", "잠깐 너무 많이 불렀어요. 조금 쉬었다가 다시 말 걸어 주세요.", "sleepy")

    if "overloaded" in low or "error code: 529" in low:
        return ApiErrorInfo("overloaded", "Claude 서버가 지금 많이 바쁘대요. 잠시 후에 다시 시도해 주세요.", "confused")

    if name == "NotFoundError" or ("error code: 404" in low and "model" in low):
        return ApiErrorInfo("model", "쓰려는 모델을 찾을 수 없대요. .env의 BANGBOO_MODEL 값을 확인해 주세요.", "confused")

    if name in ("APIConnectionError", "APITimeoutError", "ConnectError", "ConnectTimeout"):
        return ApiErrorInfo("connection", "인터넷에 연결하지 못했어요. 연결을 확인하고 다시 말 걸어 주세요.", "confused")

    if name == "InternalServerError" or "error code: 5" in low:
        return ApiErrorInfo("server", "Claude 서버에 잠깐 문제가 생겼대요. 잠시 후에 다시 시도해 주세요.", "confused")

    return ApiErrorInfo("unknown", f"알 수 없는 문제가 생겼어요. ({text[:120]})", "confused")
