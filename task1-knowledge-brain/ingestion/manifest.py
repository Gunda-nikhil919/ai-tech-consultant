"""Ingestion manifest: durable per-page state so jobs can stop and resume.

Every page's status, attempts, content hash and last error live here.
Re-running ingestion never starts from zero and never duplicates work.
"""
from __future__ import annotations

import sqlite3

from ingestion.sitemap import SitemapEntry, now_iso


def load_manifest(conn: sqlite3.Connection) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT url, lastmod, status, content_hash, title, attempts, last_error "
        "FROM pages"
    ).fetchall()
    return {r["url"]: dict(r) for r in rows}


def upsert_entries(
    conn: sqlite3.Connection, entries: list[SitemapEntry], kind_of
) -> None:
    """Insert/update sitemap entries as 'pending' without clobbering progress.

    An existing page that is already fetched keeps its fetched state; its
    lastmod is updated so the next diff only fires when lastmod changes.
    """
    ts = now_iso()
    for e in entries:
        conn.execute(
            """
            INSERT INTO pages (url, kind, lastmod, status, updated_at)
            VALUES (?, ?, ?, 'pending', ?)
            ON CONFLICT(url) DO UPDATE SET
              lastmod = excluded.lastmod,
              kind = excluded.kind,
              updated_at = excluded.updated_at,
              status = CASE WHEN pages.status = 'removed'
                            THEN 'pending' ELSE pages.status END
            """,
            (e.url, kind_of(e.url), e.lastmod, ts),
        )
    conn.commit()


def mark_removed(conn: sqlite3.Connection, urls: list[str]) -> None:
    ts = now_iso()
    for url in urls:
        conn.execute(
            "UPDATE pages SET status='removed', updated_at=? WHERE url=?",
            (ts, url),
        )
        conn.execute(
            "UPDATE articles SET active=0 WHERE url=?", (url,)
        )
        conn.execute(
            "UPDATE chunks SET active=0, updated_at=? WHERE article_url=?",
            (ts, url),
        )
    conn.commit()


def mark_fetched(
    conn: sqlite3.Connection, url: str, *, lastmod: str | None,
    content_hash: str, title: str,
) -> None:
    ts = now_iso()
    conn.execute(
        """
        UPDATE pages
        SET status='fetched', lastmod=?, content_hash=?, title=?,
            attempts=attempts+1, last_error=NULL, fetched_at=?, updated_at=?
        WHERE url=?
        """,
        (lastmod, content_hash, title, ts, ts, url),
    )
    conn.commit()


def mark_failed(conn: sqlite3.Connection, url: str, error: str) -> None:
    ts = now_iso()
    conn.execute(
        """
        UPDATE pages
        SET status='failed', attempts=attempts+1, last_error=?, updated_at=?
        WHERE url=?
        """,
        (error[:500], ts, url),
    )
    conn.commit()


def mark_unchanged(conn: sqlite3.Connection, url: str, lastmod: str | None) -> None:
    ts = now_iso()
    conn.execute(
        "UPDATE pages SET lastmod=?, updated_at=? WHERE url=?",
        (lastmod, ts, url),
    )
    conn.commit()


def queue_failed(conn: sqlite3.Connection, max_attempts: int = 5) -> list[str]:
    """Pages worth retrying on the next run (failure isolation + retry budget)."""
    rows = conn.execute(
        "SELECT url FROM pages WHERE status='failed' AND attempts < ?",
        (max_attempts,),
    ).fetchall()
    return [r["url"] for r in rows]


def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM pages GROUP BY status"
    ).fetchall()
    counts = {r["status"]: r["n"] for r in rows}
    counts.setdefault("pending", 0)
    counts.setdefault("fetched", 0)
    counts.setdefault("failed", 0)
    counts.setdefault("removed", 0)
    return counts


def urls_needing_processing(conn: sqlite3.Connection, limit: int = 0) -> list[str]:
    """Pending pages first (fresh crawl or resume), then retriable failures."""
    sql = (
        "SELECT url FROM pages WHERE status='pending' "
        "ORDER BY CASE kind WHEN 'article' THEN 0 ELSE 1 END, url"
    )
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = conn.execute(sql).fetchall()
    urls = [r["url"] for r in rows]
    if not limit or len(urls) < limit:
        remaining = limit - len(urls) if limit else 0
        failed = queue_failed(conn)
        if remaining:
            failed = failed[:remaining]
        urls.extend(failed)
    return urls
