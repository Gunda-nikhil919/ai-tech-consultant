"""Pluggable embedding backends.

Decision (see DESIGN.md): hybrid retrieval = BM25 (keyword) + dense vectors.
The dense backend is pluggable because the capstone runs in a sandbox:

  * fastembed  — local ONNX MiniLM if installed (preferred, no API cost)
  * voyage     — hosted, if VOYAGE_API_KEY is set
  * hash       — deterministic character n-gram hashing, always available.
                 Used in tests and offline mode; good enough for exact-term
                 matching, weaker on paraphrase.

`KB_EMBEDDER` forces a backend; `auto` picks the best available.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import numpy as np

from app.config import EMBEDDER

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    """fastText-style char n-gram hashing into a fixed-size vector.

    Deterministic, zero dependencies, no network. Good enough to prove the
    pipeline end-to-end; swap to fastembed/voyage for production quality.
    """

    name = "hash-ngram"
    dim = 512

    def __init__(self, dim: int = 512, ngram_min: int = 3, ngram_max: int = 5):
        self.dim = dim
        self.ngram_min = ngram_min
        self.ngram_max = ngram_max

    def _ngrams(self, token: str) -> list[str]:
        grams = []
        for n in range(self.ngram_min, self.ngram_max + 1):
            padded = f"#{token}#"
            for i in range(len(padded) - n + 1):
                grams.append(padded[i : i + n])
        return grams

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = np.zeros(self.dim, dtype=np.float32)
            tokens = _TOKEN_RE.findall(text.lower())
            for tok in tokens:
                for gram in self._ngrams(tok):
                    h = hashlib.blake2b(gram.encode(), digest_size=8).digest()
                    idx = int.from_bytes(h[:4], "little") % self.dim
                    sign = 1.0 if h[4] % 2 == 0 else -1.0
                    vec[idx] += sign
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec /= norm
            out.append(vec.tolist())
        return out


class FastEmbedEmbedder:
    """Local MiniLM via fastembed, if the package is installed."""

    name = "fastembed-minilm"

    def __init__(self):
        from fastembed import TextEmbedding  # type: ignore

        self._model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
        probe = next(iter(self._model.embed(["probe"])))
        self.dim = len(probe)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [list(map(float, v)) for v in self._model.embed(texts)]


class VoyageEmbedder:
    """Voyage AI hosted embeddings (Anthropic-recommended), if keyed."""

    name = "voyage-3"
    dim = 1024

    def __init__(self, api_key: str, model: str = "voyage-3"):
        import httpx

        self._key = api_key
        self._model = model
        self._http = httpx

    def embed(self, texts: list[str]) -> list[list[float]]:
        resp = self._http.post(
            "https://api.voyageai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {self._key}"},
            json={"model": self._model, "input": texts, "input_type": "document"},
            timeout=60,
        )
        resp.raise_for_status()
        data = sorted(resp.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]


_instance: Embedder | None = None


def get_embedder() -> Embedder:
    global _instance
    if _instance is not None:
        return _instance

    choice = EMBEDDER.lower()
    errors: list[str] = []

    def try_fastembed() -> Embedder | None:
        try:
            return FastEmbedEmbedder()
        except Exception as exc:  # not installed / model download failed
            errors.append(f"fastembed: {exc}")
            return None

    def try_voyage() -> Embedder | None:
        import os

        key = os.environ.get("VOYAGE_API_KEY", "")
        if not key:
            return None
        try:
            return VoyageEmbedder(key)
        except Exception as exc:
            errors.append(f"voyage: {exc}")
            return None

    if choice == "hash":
        _instance = HashingEmbedder()
    elif choice == "fastembed":
        _instance = try_fastembed() or HashingEmbedder()
    elif choice == "voyage":
        _instance = try_voyage() or HashingEmbedder()
    else:  # auto
        _instance = try_voyage() or try_fastembed() or HashingEmbedder()
        if isinstance(_instance, HashingEmbedder) and errors:
            print(f"[embed] falling back to hashing embedder: {'; '.join(errors)}")
    return _instance


def reset_embedder_for_tests() -> None:
    global _instance
    _instance = None
