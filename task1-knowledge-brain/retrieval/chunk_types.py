"""Shared lightweight chunk types (kept separate to avoid import cycles)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class StoredChunk:
    id: str
    article_url: str
    idx: int
    heading: str
    text: str
    images: list[dict[str, Any]] = field(default_factory=list)
    embedding: bytes | None = None
    embed_model: str = ""
