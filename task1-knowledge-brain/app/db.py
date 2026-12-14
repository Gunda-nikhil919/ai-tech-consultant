"""SQLite storage for the Knowledge Brain.

Why SQLite (documented in DESIGN.md): zero ops, one-command run, single
file to inspect, and the corpus (~1.5k articles) fits comfortably. The
storage layer is isolated behind small functions so it can be swapped for
PostgreSQL + pgvector without touching retrieval or API code.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app.config import DATA_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
  url          TEXT PRIMARY KEY,
  kind         TEXT NOT NULL,              -- article | folder | category | other
  lastmod      TEXT,
  status       TEXT NOT NULL DEFAULT 'pending',
        -- pending | fetched | failed | removed
  content_hash TEXT,
  title        TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0,
  last_error   TEXT,
  fetched_at   TEXT,
  updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS articles (
  url          TEXT PRIMARY KEY,
  title        TEXT NOT NULL,
  text         TEXT NOT NULL,
  body_json    TEXT NOT NULL,              -- sections + images, inspectable
  content_hash TEXT NOT NULL,
  fetched_at   TEXT NOT NULL,
  active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS chunks (
  id           TEXT PRIMARY KEY,           -- stable id: sha1(url#idx)
  article_url  TEXT NOT NULL,
  idx          INTEGER NOT NULL,
  heading      TEXT NOT NULL DEFAULT '',
  text         TEXT NOT NULL,
  image_json   TEXT NOT NULL DEFAULT '[]', -- image urls / descriptions attached
  embedding    BLOB,                       -- float32 vector bytes
  embed_model  TEXT NOT NULL DEFAULT '',
  active       INTEGER NOT NULL DEFAULT 1,
  updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_article ON chunks(article_url);
CREATE INDEX IF NOT EXISTS idx_chunks_active  ON chunks(active);

CREATE TABLE IF NOT EXISTS images (
  id              TEXT PRIMARY KEY,
  article_url     TEXT NOT NULL,
  image_url       TEXT NOT NULL,
  local_path      TEXT,
  alt             TEXT DEFAULT '',
  context_heading TEXT DEFAULT '',
  description     TEXT NOT NULL,
  model           TEXT NOT NULL,
  created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_images_article ON images(article_url);

CREATE TABLE IF NOT EXISTS escalations (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  question      TEXT NOT NULL,
  evidence_json TEXT NOT NULL DEFAULT '[]',
  reason        TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'open', -- open | resolved
  answer        TEXT,
  answered_by   TEXT,
  created_at    TEXT NOT NULL,
  resolved_at   TEXT
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  mode        TEXT NOT NULL,
  started_at  TEXT NOT NULL,
  finished_at TEXT,
  status      TEXT NOT NULL DEFAULT 'running', -- running | done | failed
  report_json TEXT
);

CREATE TABLE IF NOT EXISTS usage_log (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  ts           TEXT NOT NULL,
  task         TEXT NOT NULL,
  model        TEXT NOT NULL,
  input_tokens  INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd     REAL NOT NULL DEFAULT 0,
  latency_ms   REAL NOT NULL DEFAULT 0,
  meta_json    TEXT NOT NULL DEFAULT '{}'
);
"""


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: Path | str | None = None) -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn
