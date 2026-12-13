"""의미 검색(임베딩): 낱말이 달라도 뜻이 가까운 조각을 찾는다.

  "휴가 신청 방법" → "연차 사용 절차" 문서 (같은 낱말이 없어도)

- 문서 조각과 질문을 '뜻을 담은 숫자 목록(벡터)'으로 바꿔 두고, 방향이 가까운(코사인 유사도) 조각을 찾는다.
- PC 안에서 도는 다국어 모델(fastembed, ONNX)을 쓴다. 문서 내용은 밖으로 나가지 않는다.
  모델은 처음 켤 때 한 번 내려받아 data/embed_models에 둔다.
- 낱말 검색(BM25)과 섞어 쓴다(하이브리드): 파일 이름·코드명처럼 정확한 낱말은 BM25가, 표현이 다른 건 이쪽이 잡는다.
- 조각마다 내용으로 만든 키를 붙여 두고, 바뀐 조각만 새로 계산한다 (처음 한 번은 몇 분 걸릴 수 있음).
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from logic_core.logs import get_logger

MODELS = {
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2": "기본 (약 220MB, 빠름)",
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": "더 정확 (약 1GB)",
    "intfloat/multilingual-e5-large": "가장 정확 (약 2.2GB, 느림)",
}
DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_DIR = Path("data/embed_models")
BATCH = 32
LOAD_ATTEMPTS = 3                 # 모델 불러오기 재시도 횟수 (일시적 충돌 대비)
LOAD_RETRY_SECONDS = 3
SAVE_EVERY = 20            # 이만큼 묶음마다 중간 저장 (도중에 꺼져도 다시 처음부터 하지 않게)
TOP_N = 50                 # 섞기 전에 의미 검색에서 가져올 후보 수


class SemanticError(Exception):
    """사람이 읽는 말."""


def chunk_key(path: str, start: int, end: int, text: str) -> str:
    return hashlib.sha1(f"{path}\n{start}\n{end}\n{text}".encode("utf-8")).hexdigest()[:20]


class Embedder(Protocol):
    model_name: str

    def passages(self, texts: list[str]): ...      # → numpy (n, d), 길이 1로 맞춘 벡터
    def query(self, text: str): ...                # → numpy (d,)


class FastEmbedder:
    """fastembed로 PC 안에서 벡터 만들기. 처음 쓸 때 모델을 내려받는다 (배경 스레드에서 부를 것)."""

    def __init__(self, model_name: str = DEFAULT_MODEL, model_dir: Path = MODEL_DIR):
        self.model_name = model_name
        self.model_dir = Path(model_dir)
        self._model = None
        self._lock = threading.Lock()
        # E5 계열은 앞에 'query: ' / 'passage: '를 붙여야 제 성능이 난다
        self._e5 = "e5" in model_name.lower()

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            try:
                from logic_core.imports import heavy_import
                with heavy_import():
                    from fastembed import TextEmbedding
            except ImportError as e:
                raise SemanticError("의미 검색을 쓰려면 fastembed 패키지가 필요해요 (pip install fastembed).") from e
            self.model_dir.mkdir(parents=True, exist_ok=True)
            last: Exception | None = None
            for attempt in range(LOAD_ATTEMPTS):
                try:
                    self._model = TextEmbedding(self.model_name, cache_dir=str(self.model_dir))
                    return
                except Exception as e:   # 내려받기 실패, 모르는 모델, 다른 프로세스가 같은 모델을 동시에 여는 중 등
                    last = e
                    get_logger("rag").warning("의미 검색 모델 불러오기 실패 (%d/%d): %s: %s",
                                              attempt + 1, LOAD_ATTEMPTS, type(e).__name__, e,
                                              exc_info=attempt == LOAD_ATTEMPTS - 1)
                    if attempt < LOAD_ATTEMPTS - 1:
                        time.sleep(LOAD_RETRY_SECONDS)   # 방부 MCP 서버 등이 같은 폴더를 쓰는 중이면 잠시 뒤엔 됨
            raise SemanticError(f"의미 검색 모델을 준비하지 못했어요 ({type(last).__name__}). "
                                "처음 한 번은 인터넷이 필요해요.") from last

    def _embed(self, texts: list[str]):
        import numpy as np
        self.load()
        vecs = np.array(list(self._model.embed(texts, batch_size=BATCH)), dtype=np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        return vecs / np.maximum(norms, 1e-9)

    def passages(self, texts: list[str]):
        return self._embed([f"passage: {t}" if self._e5 else t for t in texts])

    def query(self, text: str):
        return self._embed([f"query: {text}" if self._e5 else text])[0]


@dataclass
class SemanticStatus:
    model: str = ""
    done: int = 0           # 벡터를 만든 조각 수
    total: int = 0          # 전체 조각 수
    running: bool = False
    error: str = ""

    def summary(self) -> str:
        if self.error:
            return f"⚠ {self.error}"
        if not self.total:
            return "아직 색인된 문서가 없어요"
        if self.done >= self.total:
            return f"준비됨 (조각 {self.total:,}개)"
        pct = self.done * 100 // max(1, self.total)
        return f"{'준비 중' if self.running else '멈춤'} — {self.done:,}/{self.total:,} 조각 ({pct}%)"


class SemanticIndex:
    """조각 키 → 벡터. data/rag/vectors.npy(float16) + vectors.json(모델·키 목록)."""

    def __init__(self, folder: str | Path = "data/rag", embedder_factory: Callable[[str], Embedder] = FastEmbedder):
        self.folder = Path(folder)
        self.factory = embedder_factory
        self.lock = threading.RLock()
        self.embedder: Embedder | None = None
        self.keys: list[str] = []
        self.vectors = None                       # numpy (n, d) float16
        self.status = SemanticStatus()
        self._load()

    @property
    def ready(self) -> bool:
        """검색에 쓸 수 있는지 (일부만 만들어졌어도 그만큼은 씀)."""
        with self.lock:
            return self.vectors is not None and len(self.keys) > 0 and self.embedder is not None

    def set_model(self, model: str) -> None:
        """모델이 바뀌면 지금까지 만든 벡터는 버린다 (모델마다 숫자의 뜻이 다름)."""
        with self.lock:
            if self.embedder is not None and self.embedder.model_name == model:
                return
            if self.status.model and self.status.model != model:
                self.keys, self.vectors = [], None
                self.status.done = 0
            self.embedder = self.factory(model)
            self.status.model = model
            self.status.error = ""

    def sync(self, chunks: list[tuple[str, str]], cancelled: Callable[[], bool] = lambda: False) -> SemanticStatus:
        """chunks: [(키, 내용)] — 지금 색인에 있는 조각들. 없는 벡터만 만들고, 사라진 조각의 벡터는 지운다."""
        import numpy as np
        with self.lock:
            embedder = self.embedder
            if embedder is None:
                raise SemanticError("모델을 먼저 정해야 해요.")
            have = dict(zip(self.keys, range(len(self.keys))))
            old_vectors = self.vectors
        wanted = [k for k, _ in chunks]
        keep_keys = [k for k in wanted if k in have]
        keep = old_vectors[[have[k] for k in keep_keys]] if (old_vectors is not None and keep_keys) else None
        missing = [(k, t) for k, t in chunks if k not in have]
        with self.lock:                                       # 사라진 조각 정리
            self.keys, self.vectors = keep_keys, keep
            self.status.total, self.status.done = len(wanted), len(keep_keys)
            self.status.running, self.status.error = bool(missing), ""
        try:
            for n, start in enumerate(range(0, len(missing), BATCH), 1):
                if cancelled():
                    break
                batch = missing[start:start + BATCH]
                vecs = embedder.passages([t for _, t in batch]).astype(np.float16)
                with self.lock:
                    self.vectors = vecs if self.vectors is None else np.vstack([self.vectors, vecs])
                    self.keys = self.keys + [k for k, _ in batch]
                    self.status.done = len(self.keys)
                if n % SAVE_EVERY == 0:
                    self._save()
        except SemanticError as e:
            with self.lock:
                self.status.error = str(e)
            raise
        finally:
            with self.lock:
                self.status.running = False
            self._save()
        return self.status

    def search(self, query: str, n: int = TOP_N) -> list[tuple[str, float]]:
        """[(조각 키, 유사도)] 가까운 순."""
        import numpy as np
        with self.lock:
            if not self.ready:
                return []
            embedder, keys, vectors = self.embedder, self.keys, self.vectors
        q = embedder.query(query).astype(np.float32)
        sims = vectors.astype(np.float32) @ q
        top = np.argsort(-sims)[:n]
        return [(keys[i], float(sims[i])) for i in top]

    def clear(self) -> None:
        with self.lock:
            self.keys, self.vectors = [], None
            self.status = SemanticStatus(model=self.status.model)
        self._save()

    # 저장
    def _load(self) -> None:
        meta_path = self.folder / "vectors.json"
        if not meta_path.exists():
            return
        try:
            import numpy as np
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            vectors = np.load(self.folder / "vectors.npy") if meta.get("keys") else None
            keys = list(meta.get("keys", []))
            if vectors is not None and len(vectors) != len(keys):
                raise ValueError("개수가 맞지 않음")
            self.keys, self.vectors = keys, vectors
            self.status = SemanticStatus(model=str(meta.get("model") or ""), done=len(keys), total=int(meta.get("total") or 0))
        except (ValueError, OSError, ImportError):
            self.keys, self.vectors, self.status = [], None, SemanticStatus()

    def _save(self) -> None:
        import numpy as np
        with self.lock:
            keys, vectors, status = list(self.keys), self.vectors, self.status
            meta = {"model": status.model, "total": status.total, "keys": keys}
        self.folder.mkdir(parents=True, exist_ok=True)
        if vectors is not None and keys:
            tmp = self.folder / "vectors.tmp.npy"
            np.save(tmp, vectors)
            tmp.replace(self.folder / "vectors.npy")
        tmp = self.folder / "vectors.tmp.json"
        tmp.write_text(json.dumps(meta), encoding="utf-8")
        tmp.replace(self.folder / "vectors.json")


def rrf_merge(rankings: list[list[int]], k: int = 60) -> list[tuple[int, float]]:
    """순위 합치기(Reciprocal Rank Fusion): 여러 검색의 순위만 보고 섞는다 (점수 단위가 달라도 됨).
    [(조각 번호, 점수)] 높은 순."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking):
            scores[idx] = scores.get(idx, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores.items(), key=lambda x: -x[1])
