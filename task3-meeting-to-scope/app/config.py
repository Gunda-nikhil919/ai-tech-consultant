"""Configuration for Meeting to Scope."""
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


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(_env("MTS_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(_env("MTS_DB_PATH", str(DATA_DIR / "mts.db")))
TRANSCRIPTS_DIR = BASE_DIR / "transcripts"

# 127.0.0.1 not "localhost": IPv6 ::1 resolution hangs when the service
# binds IPv4 only (observed as multi-second health-check timeouts).
KNOWLEDGE_URL = _env("KNOWLEDGE_BRAIN_URL", "http://127.0.0.1:8000")
KNOWLEDGE_API_KEY = _env("KNOWLEDGE_BRAIN_API_KEY", "")
KNOWLEDGE_TIMEOUT_S = float(_env("KNOWLEDGE_TIMEOUT_S", "15"))

ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY", "")
LLM_MODEL = _env("MTS_LLM_MODEL", "claude-sonnet-4-5")
LLM_MOCK = _env_bool("MTS_MOCK_LLM", False) or not ANTHROPIC_API_KEY
LLM_MAX_TOKENS = int(_env("MTS_LLM_MAX_TOKENS", "4000"))

# Long-transcript staging: turns per analysis window.
CHUNK_TURNS = int(_env("MTS_CHUNK_TURNS", "40"))

# Pricing for cost reporting (USD per MTok) — keep in sync with EVALS.md.
PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-4-5": {"input": 3.0, "output": 15.0},
    "claude-haiku-4-5": {"input": 1.0, "output": 5.0},
    "mock": {"input": 0.0, "output": 0.0},
}

# Default hourly rate for proposal pricing (configurable, never hardcoded
# into prompts — pricing assumptions must be explicit in the proposal).
DEFAULT_HOURLY_RATE = float(_env("MTS_HOURLY_RATE", "95"))
DEFAULT_CURRENCY = _env("MTS_CURRENCY", "USD")


def cost_usd(model: str, in_tok: int, out_tok: int) -> float:
    p = PRICING.get(model)
    if not p:
        return 0.0
    return (in_tok * p["input"] + out_tok * p["output"]) / 1_000_000


API_KEY = _env("MTS_API_KEY", "")
