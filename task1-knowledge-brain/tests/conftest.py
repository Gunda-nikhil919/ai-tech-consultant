"""Shared test setup: isolated temp DB, mock LLM, hashing embedder.

Environment must be set BEFORE app.config is imported — conftest is
imported by pytest before test modules, so this works.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
KB_ROOT = TEST_DIR.parent
sys.path.insert(0, str(KB_ROOT))

_TMP = tempfile.mkdtemp(prefix="kb-test-")
os.environ["KB_DB_PATH"] = str(Path(_TMP) / "knowledge.db")
os.environ["KB_DATA_DIR"] = _TMP
os.environ["KB_LLM_MOCK"] = "1"
os.environ["KB_EMBEDDER"] = "hash"
os.environ["KB_VISION"] = "0"  # no network in unit tests

import pytest  # noqa: E402


@pytest.fixture()
def db():
    """Fresh database per test, schema applied."""
    from app.db import init_db

    conn = init_db(os.environ["KB_DB_PATH"])
    for table in (
        "pages", "articles", "chunks", "images", "escalations",
        "ingestion_runs", "usage_log",
    ):
        conn.execute(f"DELETE FROM {table}")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture()
def index(db):
    """Empty search index bound to the test DB."""
    from retrieval.search import get_index

    idx = get_index()
    idx.chunks = []
    idx._built = False
    idx.rebuild(db)
    return idx


@pytest.fixture()
def client(db, index):
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c
