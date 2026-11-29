import pytest
from datetime import datetime, timedelta

from logic_core.commands import parse_energy_command
from logic_core.state import BangbooState


@pytest.mark.parametrize("text, expected", [
    ("/energy charge Full", 100),
    ("/energy charge full", 100),
    ("/energy charge MAX", 100),
    ("/energy charge 50%", 50),
    ("/energy charge 50", 50),
    ("/energy charge 0%", 0),
    ("/energy charge 12.5%", 12.5),
    ("/ENERGY CHARGE 100%", 100),
])
def test_parse_charge(text, expected):
    assert parse_energy_command(text) == expected


def test_parse_show_only():
    assert parse_energy_command("/energy") is None


@pytest.mark.parametrize("text", [
    "/energy charge", "/energy charge 150%", "/energy charge -10%",
    "/energy charge half", "/energy drain 50%", "/energy charge 50 %",
])
def test_parse_invalid(text):
    with pytest.raises(ValueError):
        parse_energy_command(text)


def test_set_energy_applies_elapsed_time_first():
    t0 = datetime(2026, 11, 30, 4, 0)
    s = BangbooState(energy=5, mood=10, last_update=t0, last_interaction=t0)
    s.set_energy(100, t0 + timedelta(hours=3))
    assert s.energy == 100                 # 3시간 소모분이 설정값에서 깎이지 않음
    assert s.last_update == t0 + timedelta(hours=3)
    assert s.mood == pytest.approx(0)      # 기분은 시간 경과만 반영 (10 - 15 → 0)
