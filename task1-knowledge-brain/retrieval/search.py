"""Hybrid retrieval: BM25 keyword + dense cosine, fused with Reciprocal
Rank Fusion (RRF).

Why hybrid (guide Step 1.7): help-center questions mix exact setting names
("change member price") that BM25 nails, with paraphrases ("how do I charge
people for membership") that need vectors. RRF needs no score calibration
between the two systems. We benchmarked variants in EVALS.md.
"""
from __future__ import annotations

import math
import re
import sqlite3
import threading
from dataclasses import dataclass

import numpy as np

from app.config import MIN_EVIDENCE_SCORE, TOP_K
from retrieval.chunk_types import StoredChunk
from retrieval.embed import get_embedder

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is",
    "are", "was", "were", "be", "it", "this", "that", "with", "as", "at",
    "by", "from", "can", "i", "we", "you", "my", "our", "your", "do",
    "does", "how", "what", "when", "if", "not", "but", "so", "no",
}


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS]


@dataclass
class Hit:
    chunk: StoredChunk
    score: float          # fused RRF score
    bm25: float
    cosine: float
    rank_bm25: int
    rank_vec: int


class SearchIndex:
    """In-memory index rebuilt from SQLite on startup and after ingestion."""

    RRF_K = 60

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.chunks: list[StoredChunk] = []
        self._doc_tokens: list[list[str]] = []
        self._df: dict[str, int] = {}
        self._avgdl: float = 0.0
        self._matrix: np.ndarray | None = None  # (n, dim) float32
        self._embedder_name = ""
        self._built = False

    # --- build ------------------------------------------------------------
    def rebuild(self, conn: sqlite3.Connection) -> int:
        from retrieval.store import load_active_chunks

        chunks = load_active_chunks(conn)
        embedder = get_embedder()
        doc_tokens = [tokenize(f"{c.heading} {c.text}") for c in chunks]

        df: dict[str, int] = {}
        for toks in doc_tokens:
            for t in set(toks):
                df[t] = df.get(t, 0) + 1
        avgdl = (sum(len(t) for t in doc_tokens) / len(doc_tokens)) if doc_tokens else 0.0

        # Embed only chunks whose stored vectors are missing/stale.
        vectors: list[np.ndarray | None] = [None] * len(chunks)
        need_idx: list[int] = []
        for i, c in enumerate(chunks):
            if c.embedding and c.embed_model == embedder.name:
                vec = np.frombuffer(c.embedding, dtype=np.float32)
                vectors[i] = vec
            else:
                need_idx.append(i)
        if need_idx:
            texts = [chunks[i].embed_text if hasattr(chunks[i], "embed_text")
                     else f"{chunks[i].heading} {chunks[i].text}" for i in need_idx]
            fresh = embedder.embed(texts)
            for i, vec in zip(need_idx, fresh):
                vectors[i] = np.asarray(vec, dtype=np.float32)

        if vectors and all(v is not None for v in vectors):
            matrix = np.vstack([v for v in vectors if v is not None]).astype(np.float32)
        else:
            matrix = None

        with self._lock:
            self.chunks = chunks
            self._doc_tokens = doc_tokens
            self._df = df
            self._avgdl = avgdl or 1.0
            self._matrix = matrix
            self._embedder_name = embedder.name
            self._built = True
        return len(chunks)

    @property
    def ready(self) -> bool:
        return self._built and bool(self.chunks)

    # --- scoring ----------------------------------------------------------
    def _bm25_all(self, query_tokens: list[str]) -> np.ndarray:
        scores = np.zeros(len(self.chunks), dtype=np.float64)
        if not self.chunks:
            return scores
        n = len(self.chunks)
        k1, b = 1.5, 0.75
        for qi, q in enumerate(query_tokens):
            df = self._df.get(q, 0)
            if df == 0:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, toks in enumerate(self._doc_tokens):
                tf = toks.count(q)
                if tf == 0:
                    continue
                dl = len(toks) or 1
                denom = tf + k1 * (1 - b + b * dl / self._avgdl)
                scores[i] += idf * tf * (k1 + 1) / denom
        return scores

    def _cosine_all(self, query: str) -> np.ndarray:
        if self._matrix is None or not self.chunks:
            return np.zeros(len(self.chunks), dtype=np.float64)
        qv = np.asarray(get_embedder().embed([query])[0], dtype=np.float32)
        denom = float(np.linalg.norm(qv)) or 1.0
        sims = self._matrix @ qv / denom
        return sims.astype(np.float64)

    def search(
        self,
        query: str,
        top_k: int = TOP_K,
        min_score: float | None = None,
        mode: str = "hybrid",
    ) -> list[Hit]:
        """mode: hybrid (RRF fusion) | bm25 (keyword only) | vector only.

        The mode switch exists for evaluation ablations (EVALS.md).
        """
        min_score = MIN_EVIDENCE_SCORE if min_score is None else min_score
        with self._lock:
            if not self._built:
                return []
            n = len(self.chunks)
            q_tokens = tokenize(query)
            bm25 = self._bm25_all(q_tokens)
            cos = self._cosine_all(query)

            def ranks(scores: np.ndarray) -> np.ndarray:
                # rank 0 = best; ties broken by index for determinism
                order = np.argsort(-scores, kind="stable")
                r = np.empty(n, dtype=np.int64)
                r[order] = np.arange(n)
                return r

            r_bm25 = ranks(bm25)
            r_vec = ranks(cos)
            # RRF: only fuse the systems selected by `mode`.
            use_bm25 = mode in ("hybrid", "bm25")
            use_vec = mode in ("hybrid", "vector")
            rrf = np.zeros(n, dtype=np.float64)
            for i in range(n):
                if use_bm25 and bm25[i] > 0:
                    rrf[i] += 1.0 / (self.RRF_K + 1 + r_bm25[i])
                if use_vec and cos[i] > 0:
                    rrf[i] += 1.0 / (self.RRF_K + 1 + r_vec[i])

            order = np.argsort(-rrf, kind="stable")[: max(top_k * 3, top_k)]
            hits: list[Hit] = []
            # RRF scores sum over the systems in use: a single-system match
            # tops out at ~1/61, so single modes need a lower floor than the
            # hybrid-calibrated MIN_EVIDENCE_SCORE.
            floor = min_score if mode == "hybrid" else min(min_score, 0.008)
            for i in order:
                if rrf[i] <= 0 or rrf[i] < floor:
                    continue
                hits.append(
                    Hit(
                        chunk=self.chunks[i],
                        score=float(rrf[i]),
                        bm25=float(bm25[i]),
                        cosine=float(cos[i]),
                        rank_bm25=int(r_bm25[i]),
                        rank_vec=int(r_vec[i]),
                    )
                )
            return hits[:top_k]


# Process-wide singleton (FastAPI app + CLI share it).
_index = SearchIndex()


def get_index() -> SearchIndex:
    return _index
