"""Typed Knowledge Brain client (Task 3 consumes Task 1 ONLY via its API)."""
from __future__ import annotations

import time
from typing import Any

import httpx

from app import config


class KnowledgeResult:
    __slots__ = ("status", "answer", "sources", "error", "latency_ms")

    def __init__(
        self,
        status: str,
        answer: str,
        sources: list[dict[str, Any]],
        error: str | None,
        latency_ms: float,
    ):
        self.status = status  # answered | insufficient_evidence | error
        self.answer = answer
        self.sources = sources
        self.error = error
        self.latency_ms = latency_ms


async def query_knowledge(
    question: str,
    client: httpx.AsyncClient | None = None,
    top_k: int = 5,
) -> KnowledgeResult:
    """POST /query with timeout + bounded retry. Returns an explicit error
    status instead of raising — feasibility must degrade to
    needs_clarification, never to invented product facts."""
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=config.KNOWLEDGE_TIMEOUT_S)
    started = time.perf_counter()
    headers = (
        {"X-API-Key": config.KNOWLEDGE_API_KEY}
        if config.KNOWLEDGE_API_KEY
        else {}
    )
    try:
        for attempt in range(3):
            try:
                resp = await client.post(
                    f"{config.KNOWLEDGE_URL}/query",
                    json={"question": question, "top_k": top_k},
                    headers=headers,
                    timeout=config.KNOWLEDGE_TIMEOUT_S,
                )
                if resp.status_code >= 500 and attempt < 2:
                    time.sleep(0.5 * (2**attempt))
                    continue
                resp.raise_for_status()
                data = resp.json()
                return KnowledgeResult(
                    status=data.get("status", "error"),
                    answer=data.get("answer", ""),
                    sources=data.get("sources", []),
                    error=data.get("error"),
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt == 2:
                    return KnowledgeResult(
                        "error", "", [], f"unreachable: {exc}",
                        (time.perf_counter() - started) * 1000,
                    )
                time.sleep(0.5 * (2**attempt))
        return KnowledgeResult("error", "", [], "retries exhausted",
                               (time.perf_counter() - started) * 1000)
    finally:
        if owns_client:
            await client.aclose()


async def health() -> bool:
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            r = await c.get(f"{config.KNOWLEDGE_URL}/health")
            return r.status_code == 200
    except Exception:
        return False
