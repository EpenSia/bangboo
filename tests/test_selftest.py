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


def test_report_file_has_bom_for_powershell5(tmp_path, monkeypatch):
    """PowerShell 5의 Get-Content는 BOM이 없으면 UTF-8을 CP949로 읽어 한글이 깨짐."""
    import logic_core.selftest as st
    monkeypatch.setattr(st, "run_checks", lambda: [], raising=False)
    out = tmp_path / "report.txt"
    try:
        st.main(str(out))
    except SystemExit:
        pass
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "점검" in out.read_text(encoding="utf-8-sig")
