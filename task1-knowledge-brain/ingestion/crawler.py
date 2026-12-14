"""Polite, resumable ingestion pipeline.

Flow (guide Steps 1.2-1.6):
  read sitemap -> diff vs manifest -> fetch new/changed -> parse ->
  (hash unchanged? skip) -> describe screenshots -> chunk -> embed ->
  atomically replace stored article -> checkpoint page status.

Safeguards: global rate delay + bounded concurrency, exponential backoff
retries for transient failures, per-page checkpointing (resume works),
idempotent replace (no duplicate chunks), and failure isolation (one bad
page never stops the run).
"""
from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import httpx

from app import config
from app.db import connect, init_db
from ingestion import manifest as mf
from ingestion.chunker import chunk_article
from ingestion.images import attach_descriptions, describe_images
from ingestion.parser import parse_article_html, parse_listing
from ingestion.sitemap import (
    SitemapDiff,
    SitemapEntry,
    classify_url,
    diff_sitemap,
    fetch_sitemap,
    now_iso,
)
from retrieval.embed import get_embedder
from retrieval.store import get_article_hash, replace_article

ProgressFn = Callable[[str, dict], Awaitable[None] | None]


@dataclass
class IngestionReport:
    mode: str = "daily"
    pages_fetched: int = 0
    pages_parsed: int = 0
    articles_new: int = 0
    articles_updated: int = 0
    articles_unchanged: int = 0
    pages_removed: int = 0
    pages_failed: int = 0
    images_described: int = 0
    chunks_stored: int = 0
    skipped_not_article: int = 0
    duration_s: float = 0.0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["errors"] = self.errors[:20]
        return d


class RateLimiter:
    """Minimum spacing between request starts, shared across workers."""

    def __init__(self, delay_s: float):
        self.delay = delay_s
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self._last + self.delay - now
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()


async def _fetch_with_retries(
    client: httpx.AsyncClient, url: str, limiter: RateLimiter
) -> str | None:
    """Returns HTML text or None on permanent failure. Retries 429/5xx."""
    last_err = ""
    for attempt in range(config.MAX_RETRIES + 1):
        await limiter.wait()
        try:
            resp = await client.get(
                url,
                headers={"User-Agent": config.USER_AGENT},
                timeout=config.REQUEST_TIMEOUT_S,
                follow_redirects=True,
            )
            if resp.status_code == 404:
                return None  # gone; caller marks removed/failed
            if resp.status_code == 429 or resp.status_code >= 500:
                retry_after = resp.headers.get("Retry-After")
                backoff = min(2**attempt + random.random(), 15)
                if retry_after:
                    try:
                        backoff = max(backoff, float(retry_after))
                    except ValueError:
                        pass
                last_err = f"HTTP {resp.status_code}"
                await asyncio.sleep(backoff)
                continue
            resp.raise_for_status()
            return resp.text
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            await asyncio.sleep(min(2**attempt + random.random(), 15))
    raise RuntimeError(f"fetch failed after retries: {last_err}")


async def run_ingestion(
    mode: str = "daily",
    budget: int = 0,
    on_progress: ProgressFn | None = None,
    db_path=None,
) -> IngestionReport:
    """Execute one ingestion run. Safe to interrupt and re-run (resume)."""
    started = time.perf_counter()
    report = IngestionReport(mode=mode)
    budget = budget or config.CRAWL_BUDGET_PAGES

    conn = init_db(db_path)
    run_id = _start_run(conn, mode)
    sem = asyncio.Semaphore(config.MAX_CONCURRENCY)
    limiter = RateLimiter(config.REQUEST_DELAY_S)
    lock = asyncio.Lock()

    async def emit(msg: str, data: dict | None = None) -> None:
        if on_progress:
            res = on_progress(msg, data or {})
            if asyncio.iscoroutine(res):
                await res

    try:
        async with httpx.AsyncClient() as client:
            # --- 1. sitemap + diff ------------------------------------
            entries = await fetch_sitemap(client, config.SITEMAP_URL)
            entries = [
                e for e in entries
                if classify_url(e.url) in ("article", "folder", "category")
            ]
            # Diff BEFORE upserting: the manifest must still hold yesterday's
            # lastmod values, otherwise change detection can never fire.
            manifest = mf.load_manifest(conn)
            diff: SitemapDiff = diff_sitemap(entries, manifest)
            mf.upsert_entries(conn, entries, classify_url)
            await emit("sitemap_diffed", diff.counts())

            if diff.removed:
                mf.mark_removed(conn, diff.removed)
                report.pages_removed = len(diff.removed)

            # --- 2. queue: new/changed first, then retriable failures ---
            queue: list[str] = [e.url for e in diff.to_process]
            seen = set(queue)
            for url in mf.queue_failed(conn):
                if url not in seen and (not budget or len(queue) < budget):
                    queue.append(url)
                    seen.add(url)
            # Resume leftovers from an interrupted run (pending rows).
            for url in mf.urls_needing_processing(conn, limit=budget):
                if url not in seen and (not budget or len(queue) < budget):
                    queue.append(url)
                    seen.add(url)
            # Articles carry the knowledge; always burn budget on them first.
            queue.sort(key=lambda u: 0 if classify_url(u) == "article" else 1)
            if budget:
                queue = queue[:budget]

            # Unchanged pages: refresh lastmod bookkeeping only.
            for e in diff.unchanged:
                mf.mark_unchanged(conn, e.url, e.lastmod)
            report.articles_unchanged = len(
                [e for e in diff.unchanged if classify_url(e.url) == "article"]
            )

            await emit("queue_ready", {"queue": len(queue)})

            # --- 3. process with bounded concurrency -------------------
            async def worker(url: str) -> None:
                async with sem:
                    try:
                        await _process_page(client, url, conn, limiter, report, lock, emit)
                    except Exception as exc:  # failure isolation
                        async with lock:
                            mf.mark_failed(conn, url, str(exc))
                            report.pages_failed += 1
                            report.errors.append(f"{url}: {exc}")
                        await emit("page_failed", {"url": url, "error": str(exc)[:200]})

            tasks = [asyncio.create_task(worker(u)) for u in queue]
            done = 0
            for coro in asyncio.as_completed(tasks):
                await coro
                done += 1
                if done % 25 == 0:
                    await emit("progress", {"done": done, "total": len(tasks)})

        report.duration_s = round(time.perf_counter() - started, 1)
        _finish_run(conn, run_id, "done", report)
        await emit("run_finished", report.to_dict())
        return report
    except Exception as exc:
        report.duration_s = round(time.perf_counter() - started, 1)
        report.errors.append(f"run aborted: {exc}")
        _finish_run(conn, run_id, "failed", report)
        await emit("run_failed", {"error": str(exc)})
        raise
    finally:
        conn.close()


async def _process_page(
    client: httpx.AsyncClient,
    url: str,
    conn: sqlite3.Connection,
    limiter: RateLimiter,
    report: IngestionReport,
    lock: asyncio.Lock,
    emit: ProgressFn,
) -> None:
    kind = classify_url(url)
    # Preserve the sitemap lastmod for this page so tomorrow's diff only
    # fires when the source actually reports a change.
    row = conn.execute("SELECT lastmod FROM pages WHERE url=?", (url,)).fetchone()
    entry_lastmod = row["lastmod"] if row else None

    html = await _fetch_with_retries(client, url, limiter)
    if html is None:
        async with lock:
            mf.mark_failed(conn, url, "HTTP 404")
            report.pages_failed += 1
        return

    async with lock:
        report.pages_fetched += 1

    if kind != "article":
        # Listings are not knowledge; record success and move on.
        listing = parse_listing(url, html)
        async with lock:
            mf.mark_fetched(
                conn, url, lastmod=entry_lastmod,
                content_hash=str(hash(tuple(listing["links"]))),
                title=listing["title"],
            )
            report.skipped_not_article += 1
        return

    article = parse_article_html(url, html)
    async with lock:
        report.pages_parsed += 1

    existing_hash = get_article_hash(conn, url)
    if existing_hash == article.content_hash:
        async with lock:
            mf.mark_fetched(
                conn, url, lastmod=entry_lastmod,
                content_hash=article.content_hash, title=article.title,
            )
        return  # idempotent: nothing changed, no re-embedding

    # --- screenshots (new/changed content only) -------------------------
    image_records = await describe_images(article, client, store=True)
    async with lock:
        report.images_described += len(image_records)
        attach_descriptions(conn, article)

    # --- chunk + embed + atomic replace ---------------------------------
    chunks = chunk_article(article)
    embedder = get_embedder()
    vectors = embedder.embed([c.embed_text for c in chunks]) if chunks else []
    chunk_dicts = [
        {
            "id": c.id,
            "idx": c.idx,
            "heading": c.heading,
            "text": c.text,
            "images": [i.to_dict() for i in c.images],
        }
        for c in chunks
    ]
    # refresh image dicts with stored descriptions
    async with lock:
        rows = conn.execute(
            "SELECT image_url, description FROM images WHERE article_url=?", (url,)
        ).fetchall()
        desc_by_url = {r["image_url"]: r["description"] for r in rows}
        for cd in chunk_dicts:
            for img in cd["images"]:
                if img["url"] in desc_by_url:
                    img["description"] = desc_by_url[img["url"]]

        replace_article(
            conn,
            url=url,
            title=article.title,
            text=article.text,
            body_json=json.dumps(article.to_dict(), ensure_ascii=False),
            content_hash=article.content_hash,
            chunks=chunk_dicts,
            embeddings=vectors,
            embed_model=embedder.name,
        )
        mf.mark_fetched(
            conn, url, lastmod=entry_lastmod,
            content_hash=article.content_hash, title=article.title,
        )
        if existing_hash is None:
            report.articles_new += 1
        else:
            report.articles_updated += 1
        report.chunks_stored += len(chunks)

    await emit(
        "article_ingested",
        {"url": url, "title": article.title[:80], "chunks": len(chunks)},
    )


# --- run bookkeeping -------------------------------------------------------
def _start_run(conn: sqlite3.Connection, mode: str) -> int:
    cur = conn.execute(
        "INSERT INTO ingestion_runs (mode, started_at, status) VALUES (?, ?, 'running')",
        (mode, now_iso()),
    )
    conn.commit()
    return int(cur.lastrowid)


def _finish_run(
    conn: sqlite3.Connection, run_id: int, status: str, report: IngestionReport
) -> None:
    conn.execute(
        "UPDATE ingestion_runs SET finished_at=?, status=?, report_json=? WHERE id=?",
        (now_iso(), status, json.dumps(report.to_dict()), run_id),
    )
    conn.commit()
