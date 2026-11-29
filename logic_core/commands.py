"""테스트·디버그용 명령어 해석.

/energy                 현재 에너지 보기
/energy charge full     에너지를 100%로
/energy charge 50%      에너지를 50%로 (지금보다 낮은 값도 그 값으로 맞춤)
"""

from __future__ import annotations

import re

ENERGY_USAGE = "사용법: /energy charge full  또는  /energy charge 50%  (0~100)"


def parse_energy_command(text: str) -> float | None:
    """'/energy charge ...'에서 목표 에너지 값을 꺼낸다. 형식이 틀리면 ValueError.

    '/energy'만 입력하면 None (현재 값 보기)."""
    parts = text.strip().split()
    if not parts or parts[0].lower() != "/energy":
        raise ValueError(ENERGY_USAGE)
    if len(parts) == 1:
        return None
    if len(parts) != 3 or parts[1].lower() != "charge":
        raise ValueError(ENERGY_USAGE)

    value = parts[2].lower()
    if value in ("full", "max"):
        return 100.0
    match = re.fullmatch(r"(\d+(?:\.\d+)?)%?", value)
    if not match:
        raise ValueError(ENERGY_USAGE)
    level = float(match.group(1))
    if not 0 <= level <= 100:
        raise ValueError("에너지는 0~100% 사이로 넣어 주세요.")
    return level
