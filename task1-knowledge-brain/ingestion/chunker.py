"""Section-aware chunking (guide Step 1.6).

Rules:
  * split at headings first — each section is a natural retrieval unit
  * long sections are split at paragraph boundaries with overlap
  * every chunk carries article title, url, heading and image refs
  * ids are stable: sha1(f"{url}#{idx}") so re-ingesting an unchanged
    article is a no-op (idempotency)
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from app.config import CHUNK_OVERLAP_CHARS, CHUNK_TARGET_CHARS
from ingestion.parser import ImageRef, ParsedArticle


@dataclass
class Chunk:
    id: str
    article_url: str
    idx: int
    heading: str
    text: str
    images: list[ImageRef] = field(default_factory=list)

    @property
    def embed_text(self) -> str:
        """Text sent to the embedder: body + image descriptions context."""
        parts = [f"{self.heading}\n{self.text}" if self.heading else self.text]
        for img in self.images:
            desc = img.context or img.alt
            if desc:
                parts.append(f"[Screenshot in this section: {desc}]")
        return "\n".join(parts)


def _stable_id(url: str, idx: int) -> str:
    return hashlib.sha1(f"{url}#{idx}".encode("utf-8")).hexdigest()[:16]


def _split_long_text(
    text: str, target: int, overlap: int
) -> list[str]:
    if len(text) <= target:
        return [text]
    paragraphs = [p for p in text.split("\n") if p.strip()]
    pieces: list[str] = []
    buf = ""
    for para in paragraphs:
        candidate = f"{buf}\n{para}".strip() if buf else para
        if len(candidate) <= target:
            buf = candidate
            continue
        if buf:
            pieces.append(buf)
        if len(para) <= target:
            buf = para
        else:
            # Hard-split a very long paragraph on sentence boundaries.
            sentences = re_split_sentences(para)
            buf = ""
            for sent in sentences:
                cand = f"{buf} {sent}".strip() if buf else sent
                if len(cand) > target and buf:
                    pieces.append(buf)
                    buf = sent[-overlap:] if overlap else ""
                else:
                    buf = cand
            if buf:
                pieces.append(buf)
            buf = ""
    if buf:
        pieces.append(buf)
    # Overlap: prepend tail of previous piece for continuity.
    if overlap and len(pieces) > 1:
        overlapped = [pieces[0]]
        for prev, cur in zip(pieces, pieces[1:]):
            tail = prev[-overlap:].lstrip()
            overlapped.append(f"{tail}\n{cur}" if tail else cur)
        pieces = overlapped
    return [p for p in pieces if p.strip()]


def re_split_sentences(text: str) -> list[str]:
    import re

    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p for p in parts if p.strip()]


def chunk_article(
    article: ParsedArticle,
    target_chars: int = CHUNK_TARGET_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    idx = 0
    for section in article.sections:
        body = section.text.strip()
        if not body and not section.images:
            continue
        pieces = _split_long_text(body, target_chars, overlap_chars) if body else [""]
        # Distribute section images across their pieces by order.
        imgs = section.images
        for i, piece in enumerate(pieces):
            # Give each piece the images anchored near it: simple strategy —
            # first piece gets first half, etc. (context heading is also on
            # every image, so even a coarse split stays truthful).
            if not imgs:
                piece_imgs: list[ImageRef] = []
            else:
                start = 0 if i == 0 else (len(imgs) * i) // len(pieces)
                end = len(imgs) if i == len(pieces) - 1 else (len(imgs) * (i + 1)) // len(pieces)
                piece_imgs = imgs[start:end]
            text = f"{section.heading}\n{piece}".strip() if piece else section.heading
            if not text and not piece_imgs:
                continue
            chunks.append(
                Chunk(
                    id=_stable_id(article.url, idx),
                    article_url=article.url,
                    idx=idx,
                    heading=section.heading,
                    text=text,
                    images=piece_imgs,
                )
            )
            idx += 1
    return chunks
