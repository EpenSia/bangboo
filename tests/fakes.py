"""테스트용 가짜 Windows 기능.

Probes()의 기본값은 진짜 Windows 기능(프로세스 목록, 예약 작업, 서비스, 프로그램 끄기 …)이라서,
테스트에서 하나라도 빠뜨리면 Windows에서는 실제 PC를 읽게 된다 → 그때그때 결과가 달라지는 테스트가 됨.
여기서 만든 Probes는 전부 '아무것도 없음'으로 시작하고, 필요한 것만 바꿔 끼운다.
"""

from logic_core.security.probes import Probes, Signature


def offline_probes(**overrides) -> Probes:
    base = dict(
        web_origin=lambda p: None,
        signature=lambda p: Signature("NotSigned"),
        hidden=lambda p: False,
        run_entries=lambda: {},
        startup_folders=lambda: [],
        scheduled_tasks=lambda: {},
        services=lambda: {},
        processes=lambda: [],
        idle_seconds=lambda: 0.0,
        gpu_usage=lambda: {},
        connections=lambda: [],
        dns_cache=lambda: {},
        kill=lambda pid: (_ for _ in ()).throw(AssertionError("테스트에서 진짜 프로그램을 끄려고 함")),
        cpu_count=4,
    )
    base.update(overrides)
    return Probes(**base)
