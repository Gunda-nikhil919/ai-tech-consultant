"""Chunk persistence: idempotent upserts, activation and expert answers.

Reprocessing an unchanged article must not create duplicates — we replace
an article's chunk set in one transaction only when the content hash
actually changed (the crawler checks the hash first).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from retrieval.chunk_types import StoredChunk  # small dataclass shared w/ search


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_article_hash(conn: sqlite3.Connection, url: str) -> str | None:
    row = conn.execute(
        "SELECT content_hash FROM articles WHERE url=?", (url,)
    ).fetchone()
    return row["content_hash"] if row else None


def replace_article(
    conn: sqlite3.Connection,
    *,
    url: str,
    title: str,
    text: str,
    body_json: str,
    content_hash: str,
    chunks: list[dict],
    embeddings: list[list[float]],
    embed_model: str,
) -> None:
    """Atomically replace an article, its chunks and embeddings."""
    import numpy as np

    ts = _now()
    assert len(chunks) == len(embeddings)
    with conn:
        conn.execute(
            """
            INSERT INTO articles (url, title, text, body_json, content_hash, fetched_at, active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(url) DO UPDATE SET
              title=excluded.title, text=excluded.text, body_json=excluded.body_json,
              content_hash=excluded.content_hash, fetched_at=excluded.fetched_at, active=1
            """,
            (url, title, text, body_json, content_hash, ts),
        )
        conn.execute("DELETE FROM chunks WHERE article_url=?", (url,))
        for ch, vec in zip(chunks, embeddings):
            conn.execute(
                """
                INSERT INTO chunks
                  (id, article_url, idx, heading, text, image_json, embedding,
                   embed_model, active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    ch["id"],
                    url,
                    ch["idx"],
                    ch["heading"],
                    ch["text"],
                    json.dumps(ch.get("images", [])),
                    np.asarray(vec, dtype=np.float32).tobytes(),
                    embed_model,
                    ts,
                ),
            )


def deactivate_article(conn: sqlite3.Connection, url: str) -> None:
    with conn:
        conn.execute("UPDATE articles SET active=0 WHERE url=?", (url,))
        conn.execute(
            "UPDATE chunks SET active=0, updated_at=? WHERE article_url=?",
            (_now(), url),
        )


def load_active_chunks(conn: sqlite3.Connection) -> list[StoredChunk]:
    rows = conn.execute(
        """
        SELECT id, article_url, idx, heading, text, image_json, embedding, embed_model
        FROM chunks WHERE active=1
        ORDER BY article_url, idx
        """
    ).fetchall()
    out: list[StoredChunk] = []
    for r in rows:
        out.append(
            StoredChunk(
                id=r["id"],
                article_url=r["article_url"],
                idx=r["idx"],
                heading=r["heading"],
                text=r["text"],
                images=json.loads(r["image_json"] or "[]"),
                embedding=r["embedding"],  # raw bytes, decoded lazily
                embed_model=r["embed_model"],
            )
        )
    return out


def add_expert_answer(
    conn: sqlite3.Connection,
    *,
    escalation_id: int,
    question: str,
    answer: str,
    embedding: list[float] | None,
    embed_model: str,
) -> str:
    """Store an expert's resolved answer as a retrievable knowledge record."""
    import numpy as np

    url = f"expert://escalation/{escalation_id}"
    ts = _now()
    chunk_id = f"expert-{escalation_id}"
    with conn:
        conn.execute(
            """
            INSERT INTO articles (url, title, text, body_json, content_hash, fetched_at, active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(url) DO UPDATE SET
              title=excluded.title, text=excluded.text, body_json=excluded.body_json,
              fetched_at=excluded.fetched_at, active=1
            """,
            (
                url,
                f"Expert answer: {question[:80]}",
                answer,
                json.dumps({"question": question, "answer": answer}),
                str(escalation_id),
                ts,
            ),
        )
        conn.execute("DELETE FROM chunks WHERE article_url=?", (url,))
        conn.execute(
            """
            INSERT INTO chunks
              (id, article_url, idx, heading, text, image_json, embedding,
               embed_model, active, updated_at)
            VALUES (?, ?, 0, ?, ?, '[]', ?, ?, 1, ?)
            """,
            (
                chunk_id,
                url,
                f"Expert answer to: {question}",
                answer,
                np.asarray(embedding, dtype=np.float32).tobytes()
                if embedding is not None
                else None,
                embed_model,
                ts,
            ),
        )
    return chunk_id


def stats(conn: sqlite3.Connection) -> dict[str, int]:
    def one(sql: str) -> int:
        return int(conn.execute(sql).fetchone()[0])

    return {
        "articles": one("SELECT COUNT(*) FROM articles WHERE active=1"),
        "chunks": one("SELECT COUNT(*) FROM chunks WHERE active=1"),
        "images": one("SELECT COUNT(*) FROM images"),
        "escalations_open": one(
            "SELECT COUNT(*) FROM escalations WHERE status='open'"
        ),
    }
