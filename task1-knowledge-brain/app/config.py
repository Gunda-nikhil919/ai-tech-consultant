"""Central configuration for the Knowledge Brain.

Every knob is environment-overridable so the same code runs in dev, tests
and the daily production job without edits.
"""
from __future__ import annotations

import os
from pathlib import Path


def _load_repo_env() -> None:
    """Load the repository-root .env if present (real env vars win)."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # dotenv optional — env vars still work
        return
    repo_env = Path(__file__).resolve().parents[2] / ".env"
    if repo_env.is_file():
        load_dotenv(repo_env, override=False)


_load_repo_env()


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.lower() not in ("", "0", "false", "no")


# --- Paths -----------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(_env("KB_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(_env("KB_DB_PATH", str(DATA_DIR / "knowledge.db")))
IMAGES_DIR = Path(_env("KB_IMAGES_DIR", str(DATA_DIR / "images")))

# --- Source ----------------------------------------------------------------
SITEMAP_URL = _env(
    "KB_SITEMAP_URL",
    "https://support.brilliantdirectories.com/support/sitemap.xml",
)
USER_AGENT = _env(
    "KB_USER_AGENT",
    "KnowledgeBrainBot/0.1 (capstone project; polite crawler; +https://example.com/bot)",
)

# --- Crawler politeness / reliability --------------------------------------
REQUEST_DELAY_S = float(_env("KB_REQUEST_DELAY", "0.6"))
MAX_CONCURRENCY = int(_env("KB_MAX_CONCURRENCY", "3"))
MAX_RETRIES = int(_env("KB_MAX_RETRIES", "3"))
REQUEST_TIMEOUT_S = float(_env("KB_REQUEST_TIMEOUT", "20"))
# 0 means "no budget" (process everything queued).
CRAWL_BUDGET_PAGES = int(_env("KB_CRAWL_BUDGET", "0"))

# --- Retrieval -------------------------------------------------------------
TOP_K = int(_env("KB_TOP_K", "6"))
# Minimum fused (RRF) score to treat retrieved evidence as relevant.
MIN_EVIDENCE_SCORE = float(_env("KB_MIN_EVIDENCE_SCORE", "0.02"))
CHUNK_TARGET_CHARS = int(_env("KB_CHUNK_TARGET", "1200"))
CHUNK_OVERLAP_CHARS = int(_env("KB_CHUNK_OVERLAP", "150"))

# --- Images ----------------------------------------------------------------
VISION_ENABLED = _env_bool("KB_VISION", True)
VISION_MAX_IMAGES_PER_ARTICLE = int(_env("KB_VISION_MAX_IMAGES", "8"))
VISION_MAX_BYTES = int(_env("KB_VISION_MAX_BYTES", "4_000_000"))

# --- LLM (Claude at the centre) -------------------------------------------
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY", "")
LLM_MODEL = _env("KB_LLM_MODEL", "claude-sonnet-4-5")
LLM_MOCK = _env_bool("KB_LLM_MOCK", False) or not ANTHROPIC_API_KEY
LLM_MAX_TOKENS = int(_env("KB_LLM_MAX_TOKENS", "2048"))

# USD per million tokens. Used only for cost reporting; update when the model
# changes (see EVALS.md).
MODEL_PRICING_USD_PER_MTOK: dict[str, dict[str, float]] = {
    "claude-sonnet-4-5": {"input": 3.0, "output": 15.0},
    "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0},
    "claude-3-5-sonnet-latest": {"input": 3.0, "output": 15.0},
    "claude-3-5-haiku-latest": {"input": 0.8, "output": 4.0},
    "claude-haiku-4-5": {"input": 1.0, "output": 5.0},
    "mock": {"input": 0.0, "output": 0.0},
}

# --- API -------------------------------------------------------------------
# If set, clients must send  X-API-Key: <value>.
API_KEY = _env("KB_API_KEY", "")

# --- Embeddings ------------------------------------------------------------
# auto -> fastembed if installed, else deterministic hashing embedder.
EMBEDDER = _env("KB_EMBEDDER", "auto")


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    prices = MODEL_PRICING_USD_PER_MTOK.get(model)
    if not prices:
        return 0.0
    return (
        input_tokens * prices["input"] + output_tokens * prices["output"]
    ) / 1_000_000
