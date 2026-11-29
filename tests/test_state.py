from datetime import datetime, timedelta

import pytest

from logic_core.state import BangbooState

T0 = datetime(2026, 11, 23, 9, 0)


def make_state(**kwargs) -> BangbooState:
    return BangbooState(last_update=T0, last_interaction=T0, **kwargs)


def test_praise_raises_mood_and_affinity():
    s = make_state(mood=0, affinity=10)
    s.apply_event("praise", T0)
    assert s.mood > 0
    assert s.affinity > 10


def test_values_stay_in_range():
    s = make_state(mood=95, energy=95, affinity=99)
    for _ in range(10):
        s.apply_event("snack", T0)
        s.apply_event("charge", T0)
    assert s.mood <= 100 and s.energy <= 100 and s.affinity <= 100


def test_energy_drains_over_time():
    s = make_state(energy=80)
    s.tick(T0 + timedelta(hours=5))
    assert s.energy == pytest.approx(60)


def test_mood_returns_to_neutral_without_overshooting():
    s = make_state(mood=10)
    s.tick(T0 + timedelta(hours=4))   # 회복량 20 > 현재 기분 10
    assert s.mood == 0


def test_gets_lonely_when_ignored():
    s = make_state(mood=0)
    s.tick(T0 + timedelta(hours=5))   # 아직 방치 기준(6시간) 전
    assert s.mood == 0
    s.tick(T0 + timedelta(hours=10))  # 기준 넘고 4시간 → 기분 하락
    assert s.mood < 0


def test_tick_in_steps_equals_tick_once():
    a, b = make_state(mood=30), make_state(mood=30)
    a.tick(T0 + timedelta(hours=12))
    for h in range(1, 13):
        b.tick(T0 + timedelta(hours=h))
    # 한 번에 12시간을 계산하든 1시간씩 12번 하든 결과가 같아야 한다
    assert a.energy == pytest.approx(b.energy)
    assert a.mood == pytest.approx(b.mood)


def test_emotion_labels():
    assert make_state(energy=10).emotion() == "sleepy"
    assert make_state(mood=-60).emotion() == "angry"
    assert make_state(mood=-20).emotion() == "sad"
    assert make_state(mood=70).emotion() == "excited"
    assert make_state(mood=30).emotion() == "happy"
    assert make_state(mood=0).emotion() == "neutral"


def test_unknown_event_raises():
    with pytest.raises(ValueError):
        make_state().apply_event("dance", T0)


def test_save_and_load(tmp_path):
    s = make_state(mood=42, energy=33, affinity=50)
    path = tmp_path / "state.json"
    s.save(path)
    loaded = BangbooState.load(path)
    assert loaded == s


def test_load_missing_file_returns_default(tmp_path):
    s = BangbooState.load(tmp_path / "none.json")
    assert s.energy == 80


# ── 꺼져 있던 시간(잠) ────────────────────────────────────
def test_wake_after_a_week_is_charged_but_a_bit_sad():
    s = make_state(mood=20, energy=10)
    s.wake(T0 + timedelta(days=7))
    assert s.energy == 100            # 자는 동안 충전됨 (예전엔 0이 됐음)
    assert s.mood == -30              # 서운하지만 상한(-30)까지만
    assert s.last_update == T0 + timedelta(days=7)


def test_wake_after_short_break_has_no_loneliness():
    s = make_state(mood=10, energy=50)
    s.wake(T0 + timedelta(hours=1))
    assert s.energy == pytest.approx(70)
    assert s.mood == pytest.approx(5)


def test_wake_then_tick_continues_normally():
    s = make_state(energy=50)
    s.wake(T0 + timedelta(hours=2))      # 90
    s.tick(T0 + timedelta(hours=4))      # 깨어 있는 2시간 → -8
    assert s.energy == pytest.approx(82)
