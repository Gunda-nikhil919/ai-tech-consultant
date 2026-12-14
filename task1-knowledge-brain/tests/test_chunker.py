"""Chunking: stability, section splitting, image attachment."""
from __future__ import annotations

from pathlib import Path

from ingestion.chunker import chunk_article
from ingestion.parser import parse_article_html

FIXTURE = Path(__file__).parent / "fixtures" / "article_sample.html"
URL = "https://support.brilliantdirectories.com/support/solutions/articles/123-test"


def _article():
    return parse_article_html(URL, FIXTURE.read_text(encoding="utf-8"))


def test_chunks_have_stable_ids():
    art = _article()
    c1 = chunk_article(art)
    c2 = chunk_article(art)
    assert [c.id for c in c1] == [c.id for c in c2]
    assert len({c.id for c in c1}) == len(c1), "ids must be unique"


def test_idempotency_across_reparse():
    """Same HTML re-parsed -> identical chunk ids (no duplicate storage)."""
    a1 = parse_article_html(URL, FIXTURE.read_text(encoding="utf-8"))
    a2 = parse_article_html(URL, FIXTURE.read_text(encoding="utf-8"))
    ids1 = {c.id for c in chunk_article(a1)}
    ids2 = {c.id for c in chunk_article(a2)}
    assert ids1 == ids2


def test_every_chunk_has_metadata():
    chunks = chunk_article(_article())
    assert chunks
    for c in chunks:
        assert c.article_url == URL
        assert c.heading
        assert c.text.strip()
        assert c.idx >= 0


def test_long_sections_split():
    art = _article()
    # shrink target so sections split
    chunks = chunk_article(art, target_chars=200, overlap_chars=40)
    assert len(chunks) > len(art.sections)


def test_images_flow_into_chunks():
    chunks = chunk_article(_article())
    with_images = [c for c in chunks if c.images]
    assert with_images, "screenshot references must reach chunks"
    for c in with_images:
        for img in c.images:
            assert img.url.startswith("http")


def test_embed_text_includes_image_context():
    chunks = chunk_article(_article())
    c = next(c for c in chunks if c.images)
    assert "Screenshot" in c.embed_text
