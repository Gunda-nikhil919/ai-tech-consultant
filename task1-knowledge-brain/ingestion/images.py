"""Screenshot understanding (guide Step 1.5).

For every article we download its in-body screenshots (freshdesk S3
attachments), ask Claude to describe what the UI shows, and store the
description next to the article so it is searchable alongside text.

Guards: size cap, per-article image cap, rate limiting through the shared
crawler, uncertainty flag instead of invented labels, and a mock path so
tests never need the network.
"""
from __future__ import annotations

import base64
import hashlib
import mimetypes
import sqlite3
from typing import Any

import httpx

from app import config
from app.db import connect
from app.llm import get_llm
from ingestion.parser import ImageRef, ParsedArticle

VISION_SYSTEM = """You describe UI screenshots from a software help center
so they become searchable. Describe ONLY what is visibly present:
interface labels, buttons, menu names, settings, dialog text.

Rules:
- Do not guess labels you cannot read. If text is illegible, say "illegible".
- If you are unsure, set uncertain=true.
- Keep it to 2-4 sentences, dense with concrete UI terms.

Return ONLY JSON: {"description": "...", "uncertain": false}"""


def _mockable_images(article: ParsedArticle) -> list[ImageRef]:
    return [
        img
        for img in article.all_images
        if not img.url.startswith("data:")
    ][: config.VISION_MAX_IMAGES_PER_ARTICLE]


async def describe_images(
    article: ParsedArticle,
    client: httpx.AsyncClient,
    *,
    store: bool = True,
) -> list[dict[str, Any]]:
    """Download + describe screenshots for one article. Returns records."""
    if not config.VISION_ENABLED:
        return []

    llm = get_llm()
    records: list[dict[str, Any]] = []
    for img in _mockable_images(article):
        record: dict[str, Any] = {
            "article_url": article.url,
            "image_url": img.url,
            "alt": img.alt,
            "context_heading": img.heading,
        }
        try:
            if llm.name == "mock":
                # Offline: reuse alt/nearby text, flag uncertainty honestly.
                fallback = img.alt or img.context or ""
                result = await llm.complete_json(
                    system=VISION_SYSTEM,
                    user=(
                        f"NEARBY TEXT: {img.heading}. {fallback}\n"
                        f"ALT TEXT: {img.alt}"
                    ),
                    task="vision",
                )
                record["description"] = result.data.get(
                    "description", fallback or "Screenshot (description unavailable)"
                )
                record["uncertain"] = True
                record["model"] = "mock"
            else:
                raw, media_type = await _download(client, img.url)
                if raw is None:
                    continue
                b64 = base64.b64encode(raw).decode()
                result = await llm.complete_json(
                    system=VISION_SYSTEM,
                    user=(
                        f"ALT TEXT: {img.alt or '(none)'}\n"
                        f"NEARBY TEXT: {img.heading}. {img.context}"
                    ),
                    task="vision",
                    images=[{"media_type": media_type, "data": b64}],
                )
                record["description"] = str(
                    result.data.get("description", "") or ""
                ).strip() or "Screenshot (no description produced)"
                record["uncertain"] = bool(result.data.get("uncertain", False))
                record["model"] = llm.model if hasattr(llm, "model") else llm.name
                local = _save_image(raw, img.url)
                record["local_path"] = str(local) if local else None
        except Exception as exc:  # one bad image must not kill ingestion
            record["description"] = f"(image processing failed: {type(exc).__name__})"
            record["uncertain"] = True
            record["model"] = "error"
        records.append(record)

    if store and records:
        _persist(records)
    return records


async def _download(
    client: httpx.AsyncClient, url: str
) -> tuple[bytes | None, str]:
    try:
        resp = await client.get(
            url,
            headers={"User-Agent": config.USER_AGENT},
            timeout=config.REQUEST_TIMEOUT_S,
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return None, ""
        data = resp.content
        if len(data) > config.VISION_MAX_BYTES:
            return None, ""
        media = resp.headers.get("content-type", "").split(";")[0].strip()
        if not media.startswith("image/"):
            media = mimetypes.guess_type(url)[0] or "image/png"
        return data, media
    except Exception:
        return None, ""


def _save_image(raw: bytes, url: str) -> Any:
    config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(url.encode()).hexdigest()[:20]
    ext = mimetypes.guess_type(url)[0]
    suffix = (ext.split("/")[-1] if ext else "png").replace("jpeg", "jpg")
    path = config.IMAGES_DIR / f"{digest}.{suffix}"
    path.write_bytes(raw)
    return path


def _persist(records: list[dict[str, Any]]) -> None:
    from datetime import datetime, timezone

    conn = connect()
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:
        for r in records:
            img_id = hashlib.sha1(
                f"{r['article_url']}|{r['image_url']}".encode()
            ).hexdigest()[:16]
            conn.execute(
                """
                INSERT INTO images
                  (id, article_url, image_url, local_path, alt, context_heading,
                   description, model, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  description=excluded.description, model=excluded.model,
                  local_path=COALESCE(excluded.local_path, images.local_path),
                  created_at=excluded.created_at
                """,
                (
                    img_id,
                    r["article_url"],
                    r["image_url"],
                    r.get("local_path"),
                    r.get("alt", ""),
                    r.get("context_heading", ""),
                    r.get("description", ""),
                    r.get("model", ""),
                    ts,
                ),
            )
    conn.close()


def attach_descriptions(conn: sqlite3.Connection, article: ParsedArticle) -> None:
    """After chunking, merge stored image descriptions back into chunk image
    metadata so retrieval evidence includes what each screenshot shows."""
    rows = conn.execute(
        "SELECT image_url, description FROM images WHERE article_url=?",
        (article.url,),
    ).fetchall()
    by_url = {r["image_url"]: dict(r) for r in rows}
    for section in article.sections:
        for img in section.images:
            stored = by_url.get(img.url)
            if stored:
                # store context as 'description' carrier on ImageRef dicts later
                img.context = stored["description"] or img.context
