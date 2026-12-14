"""Sitemap handling: fetch, parse, classify and diff against the manifest.

The diff (new / changed / unchanged / removed) is what makes daily
ingestion cheap: only pages whose lastmod (or presence) changed get
refetched.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

from app.config import SITEMAP_URL, USER_AGENT

_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

_ARTICLE_RE = re.compile(r"/support/solutions/articles/")
_FOLDER_RE = re.compile(r"/support/solutions/folders/")
_CATEGORY_RE = re.compile(r"/support/solutions/\d+$")


@dataclass(frozen=True)
class SitemapEntry:
    url: str
    lastmod: str | None = None


@dataclass
class SitemapDiff:
    new: list[SitemapEntry] = field(default_factory=list)
    changed: list[SitemapEntry] = field(default_factory=list)
    unchanged: list[SitemapEntry] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def to_process(self) -> list[SitemapEntry]:
        return self.new + self.changed

    def counts(self) -> dict[str, int]:
        return {
            "new": len(self.new),
            "changed": len(self.changed),
            "unchanged": len(self.unchanged),
            "removed": len(self.removed),
        }


def classify_url(url: str) -> str:
    if _ARTICLE_RE.search(url):
        return "article"
    if _FOLDER_RE.search(url):
        return "folder"
    if url.endswith("/support/home"):
        return "other"
    if url.rstrip("/").endswith("/support/solutions"):
        return "other"
    if _CATEGORY_RE.search(url):
        return "category"
    return "other"


def parse_sitemap(xml_text: str) -> list[SitemapEntry]:
    """Parse a sitemap (urlset) document into entries. Tolerates missing lastmod."""
    # The document may or may not carry the default namespace.
    root = ET.fromstring(xml_text)
    entries: list[SitemapEntry] = []
    for url_el in root.iter():
        if not url_el.tag.endswith("url"):
            continue
        loc = lastmod = None
        for child in url_el:
            tag = child.tag.split("}")[-1]
            if tag == "loc" and child.text:
                loc = child.text.strip()
            elif tag == "lastmod" and child.text:
                lastmod = child.text.strip()
        if loc:
            entries.append(SitemapEntry(url=loc, lastmod=lastmod))
    return entries


async def fetch_sitemap(
    client: httpx.AsyncClient, url: str = SITEMAP_URL
) -> list[SitemapEntry]:
    resp = await client.get(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=30.0,
        follow_redirects=True,
    )
    resp.raise_for_status()
    return parse_sitemap(resp.text)


def _norm_lastmod(value: str | None) -> str:
    if not value:
        return ""
    # Compare at day granularity: help centers often bump timestamps with no
    # real content change, and a same-day change still gets caught by hash.
    return value[:10]


def diff_sitemap(
    entries: list[SitemapEntry],
    manifest: dict[str, dict],
) -> SitemapDiff:
    """Compare live sitemap entries with stored page records.

    `manifest` maps url -> {"lastmod": ..., "status": ...}.
    Pages marked 'removed' in the manifest that reappear count as 'new'.
    """
    diff = SitemapDiff()
    seen: set[str] = set()
    for entry in entries:
        seen.add(entry.url)
        row = manifest.get(entry.url)
        if row is None or row.get("status") in ("removed", "pending"):
            # 'pending' = inserted but never fetched -> process it, even if
            # the lastmod we just wrote matches (fresh-install case).
            diff.new.append(entry)
        elif _norm_lastmod(row.get("lastmod")) != _norm_lastmod(entry.lastmod):
            diff.changed.append(entry)
        else:
            diff.unchanged.append(entry)
    for url, row in manifest.items():
        if url not in seen and row.get("status") != "removed":
            diff.removed.append(url)
    return diff


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
