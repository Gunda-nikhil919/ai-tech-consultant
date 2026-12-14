"""Sitemap parsing, classification and manifest diffing."""
from __future__ import annotations

from pathlib import Path

from ingestion.sitemap import (
    SitemapEntry,
    classify_url,
    diff_sitemap,
    parse_sitemap,
)

FIXTURE = Path(__file__).parent / "fixtures" / "sitemap_sample.xml"


def test_parse_fixture_sitemap():
    entries = parse_sitemap(FIXTURE.read_text(encoding="utf-8"))
    assert len(entries) > 1000
    assert all(e.url.startswith("https://") for e in entries)
    assert any(e.lastmod for e in entries)


def test_classify_url():
    base = "https://support.brilliantdirectories.com/support"
    assert classify_url(f"{base}/solutions/articles/12345-some-slug") == "article"
    assert classify_url(f"{base}/solutions/folders/12345") == "folder"
    assert classify_url(f"{base}/solutions/12000001358") == "category"
    assert classify_url(f"{base}/home") == "other"
    assert classify_url(f"{base}/solutions") == "other"


def test_diff_new_changed_unchanged_removed():
    entries = [
        SitemapEntry("https://x/new-article", "2026-12-14"),
        SitemapEntry("https://x/changed-article", "2026-12-14"),
        SitemapEntry("https://x/unchanged-article", "2026-12-13"),
        SitemapEntry("https://x/revived-article", "2026-12-14"),
    ]
    manifest = {
        "https://x/changed-article": {"lastmod": "2026-12-13", "status": "fetched"},
        "https://x/unchanged-article": {"lastmod": "2026-12-13T10:00:00", "status": "fetched"},
        "https://x/removed-article": {"lastmod": "2026-12-01", "status": "fetched"},
        "https://x/revived-article": {"lastmod": "2026-12-01", "status": "removed"},
    }
    diff = diff_sitemap(entries, manifest)
    assert {e.url for e in diff.new} == {
        "https://x/new-article", "https://x/revived-article"
    }
    assert [e.url for e in diff.changed] == ["https://x/changed-article"]
    assert [e.url for e in diff.unchanged] == ["https://x/unchanged-article"]
    assert diff.removed == ["https://x/removed-article"]
    counts = diff.counts()
    assert counts == {"new": 2, "changed": 1, "unchanged": 1, "removed": 1}


def test_day_granularity_lastmod():
    """Same-day timestamp bumps with no real change stay 'unchanged'."""
    entries = [SitemapEntry("https://x/a", "2026-12-14T08:00:00+00:00")]
    manifest = {"https://x/a": {"lastmod": "2026-12-14T02:00:00+00:00", "status": "fetched"}}
    diff = diff_sitemap(entries, manifest)
    assert len(diff.unchanged) == 1
