"""모든 테스트 공통 설정."""

import subprocess

import pytest


@pytest.fixture(autouse=True)
def no_real_commands(monkeypatch, request):
    """테스트가 실제 PC에서 명령(PowerShell, 프로그램 실행·종료 등)을 돌리지 못하게 막는다.
    빠뜨린 가짜가 있으면 Windows에서만 느려지거나 결과가 그때그때 달라지기 때문.
    정말 필요한 테스트는 @pytest.mark.real_commands 로 표시한다."""
    if request.node.get_closest_marker("real_commands"):
        return

    def blocked(*args, **kwargs):
        raise AssertionError(f"테스트에서 실제 명령을 실행하려고 함: {args[:1]}")
    monkeypatch.setattr(subprocess, "run", blocked)
    monkeypatch.setattr(subprocess, "Popen", blocked)


def pytest_configure(config):
    config.addinivalue_line("markers", "real_commands: 실제 외부 명령 실행을 허용")
