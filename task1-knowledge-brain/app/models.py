"""Typed request/response contracts for the Knowledge Brain API.

Tasks 2 (TypeScript) and 3 (Python) are written against exactly these
shapes — see shared-docs/API.md for the human-readable version.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# --- Query -----------------------------------------------------------------
class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=6, ge=1, le=20)
    include_images: bool = True
    strategy: Literal["hybrid", "bm25", "vector"] = Field(
        default="hybrid",
        description="retrieval ablation switch, used by evaluation runs",
    )


class Source(BaseModel):
    title: str
    url: str
    relevance: float = Field(description="Fused retrieval score (0..1-ish, RRF scale)")
    heading: str = ""


class ImageRef(BaseModel):
    image_url: str
    description: str
    heading: str = ""


class QueryResponse(BaseModel):
    request_id: str
    question: str
    answer: str
    status: Literal["answered", "insufficient_evidence", "error"]
    sources: list[Source] = Field(default_factory=list)
    images: list[ImageRef] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    needs_human: bool = False
    model: str = ""
    latency_ms: float = 0.0
    error: str | None = None


# --- Ingestion -------------------------------------------------------------
class IngestionRunRequest(BaseModel):
    mode: Literal["full", "daily"] = "daily"
    budget: int = Field(default=0, ge=0, le=20_000,
                        description="Max pages to process this run; 0 = all queued")


class IngestionRunStatus(BaseModel):
    run_id: int | None
    mode: str
    status: Literal["running", "done", "failed", "idle"]
    pages: dict[str, int] = Field(default_factory=dict,
        description="pending/fetched/failed/removed counts")
    report: dict | None = None
    started_at: str | None = None
    finished_at: str | None = None


# --- Escalations -----------------------------------------------------------
class EscalationCreate(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    evidence: list[Source] = Field(default_factory=list)
    reason: str = ""


class Escalation(BaseModel):
    id: int
    question: str
    evidence: list[Source] = Field(default_factory=list)
    reason: str
    status: Literal["open", "resolved"]
    answer: str | None = None
    answered_by: str | None = None
    created_at: str
    resolved_at: str | None = None


class EscalationResolve(BaseModel):
    answer: str = Field(min_length=1)
    answered_by: str = "expert"


# --- Health ----------------------------------------------------------------
class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    llm: str            # "claude:<model>" or "mock"
    embedder: str
    chunks: int
    articles: int
    version: str = "0.1.0"
