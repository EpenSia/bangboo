"""놀아주기·간식: 포인트, 간식, 미니게임, 하루 한도, 저장."""

import random
from datetime import datetime, timedelta

import pytest

from logic_core.focus import FocusTimer
from logic_core.play import (
    FREE_SNACKS_PER_DAY, GAME_POINTS_PER_DAY, PLAY_EFFECT, PLAY_EFFECT_PER_DAY, SNACKS, PlayBook, UpDown,
)
from logic_core.speech import EMOTION_STYLE
from logic_core.state import BangbooState


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 7, 9, 0)

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def book(tmp_path, clock):
    return PlayBook(tmp_path / "play.json", now=clock)


def test_free_snacks_daily_limit_and_reset(book, clock):
    for i in range(FREE_SNACKS_PER_DAY):
        out = book.feed("cookie")
        assert out.ok and out.effect == (12, 8, 1) and out.fx == "crumbs" and "쿠키" in out.text
    full = book.feed("milk")
    assert full.ok and full.effect == (0, 0, 0) and "배불러요" in full.text
    clock.t += timedelta(days=1)
    assert book.free_left() == FREE_SNACKS_PER_DAY
    assert book.feed("milk").effect == (8, 10, 1)


def test_special_snack_needs_points(book):
    out = book.feed("cake")
    assert not out.ok and "25포인트" in out.text and "더 필요" in out.text
    book.earn(30)
    out = book.feed("cake")
    assert out.ok and out.points == -25 and book.points == 5 and out.effect == (35, 20, 6)
    assert "남은 포인트 5" in out.text
    assert not book.feed("nope").ok


def test_focus_reward(book):
    assert book.focus_reward(25) == 5
    assert book.focus_reward(3) == 1
    assert book.focus_reward(180) == 12
    assert book.focus_reward(0) == 0
    assert book.points == 18


def test_game_points_daily_cap(book, clock):
    got = sum(book.earn(4, from_game=True) for _ in range(6))
    assert got == GAME_POINTS_PER_DAY and book.game_points_left() == 0
    assert book.earn(10) == 10                      # 집중 보상은 한도 없음
    clock.t += timedelta(days=1)
    assert book.earn(4, from_game=True) == 4


def test_play_effect_daily_limit(book):
    outs = [book.played("놀았다", "happy") for _ in range(PLAY_EFFECT_PER_DAY + 1)]
    assert outs[0].effect == PLAY_EFFECT and outs[-1].effect == (0, -1, 0)


def test_tired_bangboo_wont_play(book):
    assert book.can_play(80) is None
    out = book.can_play(5)
    assert not out.ok and "간식" in out.text


class FixedRng(random.Random):
    def __init__(self, pick):
        super().__init__(0)
        self.pick = pick

    def choice(self, seq):
        return self.pick


@pytest.mark.parametrize("mine, theirs, result, points", [
    ("가위", "보", "win", 1), ("가위", "바위", "lose", 0), ("보", "보", "draw", 0), ("바위", "가위", "win", 1),
])
def test_rps(book, mine, theirs, result, points):
    out = book.rps(mine, FixedRng(theirs))
    assert out.ok and out.points == points and book.rec.rps[result] == 1
    assert theirs in out.text
    assert not book.rps("주먹").ok


def test_reaction(book):
    first = book.reaction(320)
    assert "320ms" in first.text and first.points == 0       # 첫 기록은 포인트 없음
    better = book.reaction(250)
    assert "최고 기록" in better.text and better.points == 2 and book.rec.reaction_best_ms == 250
    slower = book.reaction(500)
    assert "느긋" in slower.text and slower.points == 0 and book.rec.reaction_best_ms == 250
    early = book.reaction(None)
    assert "신호 전에" in early.text


def test_updown_win_and_lose(book):
    game = UpDown(book, random.Random(1))
    answer = game.answer
    low = game.guess(answer - 1) if answer > 1 else game.guess(answer + 1)
    assert ("업" in low.text or "다운" in low.text) and not low.announce
    win = game.guess(answer)
    assert win.announce and win.ok and "2번 만에" in win.text and win.points == 5 and book.rec.updown_best == 2
    assert not game.guess(answer).ok                         # 끝난 판
    lose = UpDown(book, random.Random(2))
    wrong = 1 if lose.answer != 1 else 2
    outs = [lose.guess(wrong) for _ in range(UpDown.TRIES)]
    assert "땡" in outs[-1].text and str(lose.answer) in outs[-1].text
    assert not UpDown(book).guess(0).ok


def test_emotions_are_real(book):
    outs = [book.feed(s.id) for s in SNACKS] + [book.rps("가위", FixedRng(x)) for x in ("가위", "바위", "보")]
    outs += [book.reaction(None), book.reaction(100), book.can_play(0)]
    for o in outs:
        assert o.emotion in EMOTION_STYLE


def test_persisted(tmp_path, clock):
    a = PlayBook(tmp_path / "p.json", now=clock)
    a.earn(12)
    a.rps("가위", FixedRng("보"))
    b = PlayBook(tmp_path / "p.json", now=clock)
    assert b.points == 13 and b.rec.rps["win"] == 1
    (tmp_path / "bad.json").write_text("[1,2]", encoding="utf-8")
    assert PlayBook(tmp_path / "bad.json", now=clock).points == 0


def test_summary(book):
    book.earn(7)
    assert "간식 포인트 7" in book.summary() and "반응속도 최고 없음" in book.summary()


def test_state_apply_effect_uses_affinity_bonus():
    s = BangbooState()
    s.mood, s.energy, s.affinity = 0, 50, 100
    now = s.last_update
    s.apply_effect(10, 20, 1, now)
    assert s.mood == pytest.approx(15) and s.energy == 70 and s.affinity == 100 and s.last_interaction == now


def test_focus_event_reports_finished_minutes(tmp_path):
    clock = Clock()
    t = FocusTimer(tmp_path / "f.json", now=clock)
    t.start(25, 5, 2)
    clock.t += timedelta(minutes=25)
    [e] = t.poll()
    assert e.kind == "break" and e.focus_minutes == 25
    clock.t += timedelta(minutes=5)
    [e] = t.poll()
    assert e.kind == "focus" and e.focus_minutes == 0
    clock.t += timedelta(hours=2)                       # 꺼져 있던 동안 지나간 집중도 합쳐서
    [e] = t.poll()
    assert e.kind == "done" and e.focus_minutes == 25


@pytest.mark.parametrize("text, tab", [
    ("/play", "가위바위보"), ("/snack", "간식"), ("/간식", "간식"), ("놀아줘", "가위바위보"), ("방부야 놀자", "가위바위보"),
    ("간식 줄게", "간식"), ("쿠키 하나 줄게", "간식"), ("케이크 먹을래?", "간식"), ("가위바위보 하자", "가위바위보"),
    ("반응속도 게임 하자", "반응속도"), ("업다운 하자", "숫자 맞히기"), ("게임 하자", "가위바위보"),
])
def test_wants_play(text, tab):
    from desktop.ui_logic import wants_play
    assert wants_play(text) == tab


@pytest.mark.parametrize("text", ["나 간식 먹었어", "오늘 뭐 먹지", "놀이공원 가고 싶다", "게임 추천해줘", "주말에 뭐 하고 놀까", ""])
def test_not_play(text):
    from desktop.ui_logic import wants_play
    assert wants_play(text) is None
