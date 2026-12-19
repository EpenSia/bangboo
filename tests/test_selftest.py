"""묶음 점검 (--selftest) 보고서."""

from logic_core.selftest import Check, report, run_checks


def boom():
    raise ImportError("없음")


def test_all_ok():
    text, code = report(run_checks([Check("a", True, lambda: "좋아요"), Check("b", False, lambda: None)]), "0.2.0")
    assert code == 0 and "✔ a — 좋아요" in text and "✔ b — OK" in text and "모든 기능" in text


def test_optional_missing():
    text, code = report(run_checks([Check("a", True, lambda: "x"), Check("음성", False, boom)]))
    assert code == 2 and "△ 음성 — ImportError: 없음" in text


def test_required_missing():
    text, code = report(run_checks([Check("키", True, boom), Check("음성", False, boom)]))
    assert code == 1 and "✖ 키" in text and "나눠 주면 안 돼요" in text


def test_real_checks_cover_new_features():
    from logic_core.selftest import CHECKS
    names = " ".join(c.name for c in CHECKS)
    for word in ("anthropic", "keyring", "QtMultimedia", "faster-whisper", "VAD", "fastembed", "onnxruntime", "edge-tts", "Pillow", "pypdf", "olefile"):
        assert word in names
