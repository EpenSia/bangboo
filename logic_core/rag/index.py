"""문서 색인과 검색 (PC 안에서만, API 비용 없음).

- 문서를 약 800자 조각(chunk)으로 나누고, 조각마다 시작·끝 줄 번호를 기록한다.
- 검색은 BM25: 질문의 낱말이 조각에 얼마나 자주, 얼마나 드물게 나오는지로 점수를 매긴다.
  한국어는 조사가 붙어도 맞도록 글자 2-gram으로, 영어·코드는 낱말 그대로 쓴다.
- 바뀐 파일만 다시 읽는다 (크기·수정 시각 비교). 지워진 파일은 색인에서 뺀다.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from logic_core.rag.loaders import SKIP_DIRS, UnsupportedFile, is_supported, load_text

CHUNK_CHARS = 800
OVERLAP_LINES = 2
MAX_CHUNKS = 20_000
MAX_FILES = 5_000
BM25_K1, BM25_B = 1.5, 0.75
MAX_HITS_PER_FILE = 2


# ── 낱말 나누기 ───────────────────────────────────────────
_WORD = re.compile(r"[0-9A-Za-z_]+|[가-힣]+")


def tokenize(text: str) -> list[str]:
    tokens = []
    for word in _WORD.findall(text.lower()):
        if "가" <= word[0] <= "힣":
            tokens += [word] if len(word) == 1 else [word[i:i + 2] for i in range(len(word) - 1)]
        else:
            tokens.append(word)
            if "_" in word:                       # snake_case → 낱말로도
                tokens += [w for w in word.split("_") if w]
    return tokens


# ── 조각 나누기 ───────────────────────────────────────────
@dataclass
class Chunk:
    path: str
    start_line: int     # 1부터
    end_line: int
    text: str


def split_chunks(path: str, text: str, size: int = CHUNK_CHARS, overlap: int = OVERLAP_LINES) -> list[Chunk]:
    lines = text.splitlines()
    chunks, buf, start = [], [], 0
    length = 0
    for i, line in enumerate(lines):
        if not buf:
            start = i
        buf.append(line)
        length += len(line) + 1
        if length >= size:
            body = "\n".join(buf).strip()
            if body:
                chunks.append(Chunk(path, start + 1, i + 1, body))
            keep = buf[-overlap:] if overlap and len(buf) > overlap else []
            buf, length = keep, sum(len(x) + 1 for x in keep)
            start = i - len(keep) + 1
    body = "\n".join(buf).strip()
    if body and (not chunks or chunks[-1].end_line < len(lines)):
        chunks.append(Chunk(path, start + 1, len(lines), body))
    return chunks


# ── 색인 ──────────────────────────────────────────────────
@dataclass
class Hit:
    path: str
    start_line: int
    end_line: int
    text: str
    score: float


@dataclass
class IndexStatus:
    files: int = 0
    chunks: int = 0
    skipped: int = 0
    updated_at: str = ""
    errors: list[str] = field(default_factory=list)


class DocumentIndex:
    def __init__(self, path: str | Path = "data/rag/index.json"):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.files: dict[str, dict] = {}       # 경로 → {"stamp": [크기, 수정시각], "chunks": [...]}
        self.status = IndexStatus()
        self._postings: dict[str, dict[int, int]] = {}
        self._chunks: list[Chunk] = []
        self._lengths: list[int] = []
        self._load()

    # 갱신
    def update(self, folders: list[Path], exclude: list[Path] | None = None,
               progress: Callable[[int], None] | None = None) -> IndexStatus:
        """폴더를 훑어 바뀐 파일만 다시 읽는다."""
        exclude = [e.resolve() for e in (exclude or [])]
        found: dict[str, list] = {}
        for root in folders:
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                here = Path(dirpath)
                dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")
                               and (here / d).resolve() not in exclude]
                for name in filenames:
                    p = here / name
                    if not is_supported(p):
                        continue
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    found[str(p)] = [st.st_size, int(st.st_mtime)]
                    if len(found) >= MAX_FILES:
                        break

        with self.lock:
            old = dict(self.files)
        new_files, skipped, errors = {}, 0, []
        for i, (path, stamp) in enumerate(found.items()):
            if progress and i % 50 == 0:
                progress(i)
            if path in old and old[path]["stamp"] == stamp:
                new_files[path] = old[path]
                continue
            try:
                text = load_text(Path(path))
            except UnsupportedFile as e:
                skipped += 1
                if len(errors) < 20 and "pypdf" in str(e):
                    errors.append(f"{Path(path).name}: {e}")
                continue
            new_files[path] = {"stamp": stamp, "chunks": [asdict(c) for c in split_chunks(path, text)]}

        with self.lock:
            self.files = new_files
            self.status = IndexStatus(updated_at=datetime.now().isoformat(timespec="seconds"),
                                      skipped=skipped, errors=errors)
            self._rebuild()
            self._save()
            return self.status

    def clear(self) -> None:
        with self.lock:
            self.files = {}
            self.status = IndexStatus()
            self._rebuild()
            self._save()

    def _rebuild(self) -> None:
        chunks = []
        for info in self.files.values():
            chunks += [Chunk(**c) for c in info["chunks"]]
        chunks = chunks[:MAX_CHUNKS]
        postings: dict[str, dict[int, int]] = defaultdict(dict)
        lengths = []
        for i, chunk in enumerate(chunks):
            counts = Counter(tokenize(chunk.text) + tokenize(Path(chunk.path).name))   # 파일 이름도 검색에 반영
            lengths.append(sum(counts.values()))
            for term, tf in counts.items():
                postings[term][i] = tf
        self._chunks, self._postings, self._lengths = chunks, dict(postings), lengths
        self.status.files = len(self.files)
        self.status.chunks = len(chunks)

    # 검색
    def search(self, query: str, k: int = 5) -> list[Hit]:
        with self.lock:
            chunks, postings, lengths = self._chunks, self._postings, self._lengths
        terms = set(tokenize(query))
        if not chunks or not terms:
            return []
        n = len(chunks)
        avg = sum(lengths) / n
        scores: dict[int, float] = defaultdict(float)
        for term in terms:
            docs = postings.get(term)
            if not docs:
                continue
            idf = math.log(1 + (n - len(docs) + 0.5) / (len(docs) + 0.5))
            for i, tf in docs.items():
                norm = tf * (BM25_K1 + 1) / (tf + BM25_K1 * (1 - BM25_B + BM25_B * lengths[i] / avg))
                scores[i] += idf * norm
        hits, per_file = [], Counter()
        for i, score in sorted(scores.items(), key=lambda x: -x[1]):
            c = chunks[i]
            if per_file[c.path] >= MAX_HITS_PER_FILE:
                continue      # 한 파일이 결과를 다 차지하지 않게
            per_file[c.path] += 1
            hits.append(Hit(c.path, c.start_line, c.end_line, c.text, round(score, 3)))
            if len(hits) >= k:
                break
        return hits

    def contains_file(self, path: str) -> bool:
        with self.lock:
            return str(path) in self.files

    # 저장
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.files = data.get("files", {})
            self.status = IndexStatus(**data.get("status", {}))
        except (json.JSONDecodeError, TypeError):
            self.files, self.status = {}, IndexStatus()
        self._rebuild()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"files": self.files, "status": asdict(self.status)}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self.path)
