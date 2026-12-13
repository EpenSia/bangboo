"""의미 검색(임베딩) 테스트: 가짜 모델로 '낱말은 달라도 뜻이 같은' 문서를 찾는지, 바뀐 조각만 계산하는지, 저장·섞기."""

import pytest

np = pytest.importorskip("numpy")

from logic_core.rag.assistant import RagIndexer, RagSettings, make_search_documents_tool  # noqa: E402
from logic_core.rag.index import DocumentIndex  # noqa: E402
from logic_core.rag.semantic import (  # noqa: E402
    DEFAULT_MODEL, FastEmbedder, SemanticError, SemanticIndex, SemanticStatus, rrf_merge,
)
from logic_core.settings import Settings  # noqa: E402

# 뜻 묶음: 같은 묶음의 낱말은 같은 방향 (진짜 모델이 하는 일을 아주 단순하게 흉내)
CONCEPTS = {"휴가": 0, "연차": 0, "쉬는": 0, "신청": 1, "사용": 1, "절차": 1, "방법": 1,
            "서버": 2, "배포": 2, "deploy": 2, "점심": 3, "메뉴": 3, "식당": 3}


class FakeEmbedder:
    def __init__(self, model_name):
        self.model_name = model_name
        self.embedded = 0

    def _vec(self, text):
        v = np.zeros(5, dtype=np.float32)
        for word, dim in CONCEPTS.items():
            if word in text:
                v[dim] += 1
        v[4] = 0.01                                     # 아무 뜻도 없을 때 0벡터가 되지 않게
        return v / np.linalg.norm(v)

    def passages(self, texts):
        self.embedded += len(texts)
        return np.stack([self._vec(t) for t in texts])

    def query(self, text):
        return self._vec(text)


def make_docs(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "인사규정.md").write_text("# 연차 사용 절차\n연차는 그룹웨어에서 결재를 올린다.\n", encoding="utf-8")
    (docs / "운영.md").write_text("# 서버 배포\nmain 브랜치에 머지하면 deploy 스크립트가 돈다.\n", encoding="utf-8")
    (docs / "생활.md").write_text("# 점심 메뉴\n근처 식당 목록.\n", encoding="utf-8")
    return docs


@pytest.fixture
def setup(tmp_path):
    docs = make_docs(tmp_path)
    index = DocumentIndex(tmp_path / "rag" / "index.json")
    index.update([docs])
    made = []
    sem = SemanticIndex(tmp_path / "rag", embedder_factory=lambda m: made.append(FakeEmbedder(m)) or made[-1])
    sem.set_model(DEFAULT_MODEL)
    return index, sem, made, docs, tmp_path


def test_meaning_finds_document_with_different_words(setup):
    index, sem, made, docs, _ = setup
    assert index.search("휴가 신청 방법") == []                     # 낱말 검색만으로는 못 찾음 (겹치는 낱말 없음)
    sem.sync(index.embed_items())
    hits = index.search("휴가 신청 방법", k=3, semantic=sem)
    assert hits and hits[0].path.endswith("인사규정.md")


def test_hybrid_keeps_exact_word_matches(setup):
    index, sem, made, docs, _ = setup
    sem.sync(index.embed_items())
    hits = index.search("그룹웨어 결재", k=3, semantic=sem)
    assert hits[0].path.endswith("인사규정.md")                     # 낱말이 정확히 맞는 건 그대로 위에


def test_only_changed_chunks_are_embedded(setup):
    index, sem, made, docs, _ = setup
    sem.sync(index.embed_items())
    first = made[0].embedded
    assert first == index.status.chunks
    sem.sync(index.embed_items())
    assert made[0].embedded == first                                # 바뀐 게 없으면 다시 계산하지 않음
    (docs / "새문서.md").write_text("휴가 일정 공유\n", encoding="utf-8")
    (docs / "생활.md").unlink()
    index.update([docs])
    st = sem.sync(index.embed_items())
    assert made[0].embedded == first + 1                            # 새 조각 하나만
    assert st.done == st.total == index.status.chunks               # 지운 문서의 벡터는 빠짐


def test_vectors_are_saved_and_loaded(setup):
    index, sem, made, docs, tmp = setup
    sem.sync(index.embed_items())
    again = SemanticIndex(tmp / "rag", embedder_factory=FakeEmbedder)
    assert again.status.done == index.status.chunks and not again.ready   # 모델을 정하기 전엔 검색에 안 씀
    again.set_model(DEFAULT_MODEL)
    assert again.ready and index.search("쉬는 날 신청", semantic=again)[0].path.endswith("인사규정.md")


def test_model_change_discards_old_vectors(setup):
    index, sem, made, docs, _ = setup
    sem.sync(index.embed_items())
    sem.set_model("intfloat/multilingual-e5-large")
    assert sem.status.done == 0 and not sem.ready                    # 모델마다 숫자의 뜻이 달라서 버림
    sem.sync(index.embed_items())
    assert sem.ready and made[-1].model_name == "intfloat/multilingual-e5-large"


def test_cancel_keeps_progress(setup, monkeypatch):
    import logic_core.rag.semantic as semantic_mod
    index, sem, made, docs, tmp = setup
    monkeypatch.setattr(semantic_mod, "BATCH", 1)
    calls = []
    st = sem.sync(index.embed_items(), cancelled=lambda: calls.append(1) or len(calls) > 2)
    assert st.done == 2 and st.total == index.status.chunks and not st.running
    assert "준비 중" not in st.summary() and "멈춤" in st.summary()
    assert SemanticIndex(tmp / "rag", embedder_factory=FakeEmbedder).status.done == 2   # 중간까지 저장됨


def test_status_summary():
    assert SemanticStatus(total=0).summary() == "아직 색인된 문서가 없어요"
    assert SemanticStatus(done=5, total=5).summary() == "준비됨 (조각 5개)"
    assert "50%" in SemanticStatus(done=5, total=10, running=True).summary()
    assert SemanticStatus(error="모델 없음").summary() == "⚠ 모델 없음"


def test_rrf_merge():
    merged = rrf_merge([[1, 2, 3], [3, 1]])
    assert [i for i, _ in merged] == [1, 3, 2]                      # 둘 다 상위인 1이 맨 위


# ── 연결 (설정·색인 스레드·도구) ────────────────────────
def test_settings_roundtrip(tmp_path):
    s = Settings.load(tmp_path / "settings.json")
    assert not s.rag.semantic and s.rag.semantic_model == DEFAULT_MODEL
    s.rag.semantic, s.rag.semantic_model = True, "intfloat/multilingual-e5-large"
    s.save()
    r = Settings.load(tmp_path / "settings.json").rag
    assert r.semantic and r.semantic_model == "intfloat/multilingual-e5-large"
    assert RagSettings.from_dict({"semantic_model": "없는 모델"}).semantic_model == DEFAULT_MODEL


def test_indexer_builds_vectors_when_enabled(setup):
    index, sem, made, docs, _ = setup
    settings = RagSettings(enabled=True, folders=[str(docs)], semantic=True)
    RagIndexer(index, lambda: settings, semantic=sem).run_once()
    assert sem.ready and sem.status.done == index.status.chunks
    settings.semantic = False
    sem2 = SemanticIndex(docs.parent / "rag2", embedder_factory=FakeEmbedder)
    RagIndexer(index, lambda: settings, semantic=sem2).run_once()
    assert not sem2.ready                                            # 꺼져 있으면 만들지 않음


def test_search_tool_uses_meaning_and_falls_back(setup):
    index, sem, made, docs, _ = setup
    settings = RagSettings(enabled=True, folders=[str(docs)], semantic=True)
    tool = make_search_documents_tool(index, lambda: settings, sem)
    out = tool.func({"query": "점심"})
    assert out["검색 방식"] == "낱말"                                 # 아직 벡터가 없으면 낱말만
    sem.sync(index.embed_items())
    out = tool.func({"query": "휴가 신청 방법"})
    assert out["검색 방식"] == "낱말 + 뜻(의미 검색)" and out["결과"][0]["파일"] == "인사규정.md"

    def broken(_q):
        raise RuntimeError("모델 깨짐")
    sem.embedder.query = broken
    out = tool.func({"query": "서버 배포"})
    assert out["검색 방식"] == "낱말" and out["결과"][0]["파일"] == "운영.md"   # 모델이 깨져도 낱말 검색은 됨


def test_fastembed_missing_package(monkeypatch, tmp_path):
    import builtins
    real = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "fastembed":
            raise ImportError("no")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(SemanticError, match="fastembed"):
        FastEmbedder(DEFAULT_MODEL, tmp_path).load()


def test_e5_prefixes():
    e = FastEmbedder("intfloat/multilingual-e5-large")
    seen = []
    e._embed = lambda texts: seen.extend(texts) or np.zeros((len(texts), 3))
    e.passages(["문서"])
    e.query("질문")
    assert seen == ["passage: 문서", "query: 질문"]


def test_stuck_meaning_search_does_not_block_answer(setup, monkeypatch):
    """의미 검색이 멈춰도 대답이 '생각하는 중'에 갇히지 않고 낱말 검색으로 돌아와야 함."""
    import threading
    import time

    import logic_core.rag.assistant as assistant_mod
    index, sem, made, docs, _ = setup
    sem.sync(index.embed_items())
    monkeypatch.setattr(assistant_mod, "SEMANTIC_TIMEOUT", 0.2)
    release = threading.Event()
    calls = []

    def hang(_q):
        calls.append(1)
        release.wait(5)
        return np.zeros(5, dtype=np.float32)
    sem.embedder.query = hang
    tool = make_search_documents_tool(index, lambda: RagSettings(enabled=True, folders=[str(docs)], semantic=True), sem)
    started = time.monotonic()
    out = tool.func({"query": "서버 배포"})
    assert time.monotonic() - started < 2
    assert out["검색 방식"] == "낱말" and out["결과"][0]["파일"] == "운영.md"
    out = tool.func({"query": "서버 배포"})
    assert out["검색 방식"] == "낱말" and len(calls) == 1          # 한 번 멈췄으면 이번 실행 동안은 기다리지 않음
    release.set()


def test_model_load_retries_after_transient_error(tmp_path, monkeypatch):
    """다른 프로세스(방부 MCP 서버 등)가 같은 모델을 동시에 여는 중이면 잠깐 실패할 수 있음 → 다시 시도."""
    import sys
    import types
    from logic_core.rag import semantic as sem
    calls = []

    class FlakyTextEmbedding:
        def __init__(self, name, cache_dir):
            calls.append(name)
            if len(calls) == 1:
                raise AttributeError("'NoneType' object has no attribute 'get'")

    monkeypatch.setitem(sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=FlakyTextEmbedding))
    monkeypatch.setattr(sem, "LOAD_RETRY_SECONDS", 0)
    e = sem.FastEmbedder("some-model", tmp_path)
    e.load()
    assert len(calls) == 2 and e._model is not None


def test_model_load_gives_up_with_friendly_error(tmp_path, monkeypatch):
    import sys
    import types
    import pytest
    from logic_core.rag import semantic as sem

    class Broken:
        def __init__(self, name, cache_dir):
            raise AttributeError("boom")

    monkeypatch.setitem(sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=Broken))
    monkeypatch.setattr(sem, "LOAD_RETRY_SECONDS", 0)
    with pytest.raises(sem.SemanticError, match="AttributeError"):
        sem.FastEmbedder("some-model", tmp_path).load()
