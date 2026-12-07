from desktop import play_hud as ph
from logic_core.play import PlayBook


def test_play_nav_codes_and_tips():
    tabs = [ph.TAB_SNACK, ph.TAB_RPS, ph.TAB_REACTION, ph.TAB_UPDOWN]
    assert [ph.play_code(t, i) for i, t in enumerate(tabs)] == ["SNACK // 01", "RPS // 02", "REACT // 03", "UPDOWN // 04"]
    assert all(ph.play_tip(t) != "웅나?" for t in tabs)
    assert ph.play_tip("없는 탭") == "웅나?"


def test_record_tiles_reflect_book(tmp_path):
    book = PlayBook(tmp_path / "play.json")
    tiles = ph.record_tiles(book)
    assert [t.code for t in tiles] == ["POINT", "SNACK", "WIN", "REACT", "UPDOWN", "TODAY"]
    assert tiles[0].detail == "0P" and not tiles[0].on
    book.rec.rps["win"] = 2
    book.rec.reaction_best_ms = 231
    tiles = ph.record_tiles(book)
    assert tiles[2].on and tiles[2].detail.startswith("2승")
    assert tiles[3].detail == "231ms"


def test_play_ticker(tmp_path):
    book = PlayBook(tmp_path / "play.json")
    msgs = ph.play_ticker(book, "방부")
    text = " ".join(m for m, _ in msgs)
    assert "간식 포인트 0P" in text and "방부" in text
    assert all(c in ("lime", "orange", "cyan", "pink", "cream") for _, c in msgs)
