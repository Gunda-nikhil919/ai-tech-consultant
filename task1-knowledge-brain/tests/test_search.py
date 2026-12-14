"""Hybrid retrieval tests: BM25 + vectors via RRF, on synthetic articles."""
from __future__ import annotations

import json

from retrieval.store import replace_article


def _seed(db, url: str, title: str, text: str, heading: str = "") -> None:
    from retrieval.embed import get_embedder

    emb = get_embedder()
    chunk = {
        "id": f"t-{abs(hash(url)) % 10**8}",
        "idx": 0,
        "heading": heading or title,
        "text": f"{heading or title}\n{text}",
        "images": [],
    }
    vec = emb.embed([f"{heading or title} {text}"])[0]
    replace_article(
        db,
        url=url,
        title=title,
        text=text,
        body_json=json.dumps({"title": title}),
        content_hash=str(abs(hash(text))),
        chunks=[chunk],
        embeddings=[vec],
        embed_model=emb.name,
    )


def test_index_rebuild_and_search(db, index):
    _seed(
        db, "https://kb.test/refund-policy",
        "Refund policy",
        "Refunds are issued within 14 days of payment for annual plans. "
        "Contact billing to start a refund.",
    )
    _seed(
        db, "https://kb.test/logo-update",
        "Change your logo",
        "Open Site Settings, then Branding, and upload a new logo image. "
        "Save to apply.",
    )
    n = index.rebuild(db)
    assert n == 2

    hits = index.search("how do I get a refund on my plan", top_k=2)
    assert hits, "refund question must retrieve something"
    assert hits[0].chunk.article_url == "https://kb.test/refund-policy"
    assert hits[0].score > 0

    hits2 = index.search("upload new logo branding", top_k=2)
    assert hits2[0].chunk.article_url == "https://kb.test/logo-update"


def test_irrelevant_query_scores_low(db, index):
    _seed(db, "https://kb.test/logo", "Logo", "Upload a logo in branding settings.")
    index.rebuild(db)
    hits = index.search("zebra quantum trombone", top_k=5, min_score=0.0)
    # nothing relevant: fused score should be tiny
    assert not hits or hits[0].score < 0.05


def test_inactive_chunks_excluded(db, index):
    from retrieval.store import deactivate_article

    _seed(db, "https://kb.test/old", "Old article", "deprecated feature xyz")
    index.rebuild(db)
    assert index.search("deprecated feature xyz", top_k=3)

    deactivate_article(db, "https://kb.test/old")
    index.rebuild(db)
    assert index.search("deprecated feature xyz", top_k=3) == []


def test_replacing_article_replaces_chunks(db, index):
    _seed(db, "https://kb.test/page", "Title", "original content alpha beta")
    index.rebuild(db)
    assert len(index.chunks) == 1

    _seed(db, "https://kb.test/page", "Title", "updated content gamma delta")
    index.rebuild(db)
    assert len(index.chunks) == 1, "re-ingest must not duplicate chunks"
    hits = index.search("gamma delta", top_k=3)
    assert hits and "gamma" in hits[0].chunk.text
