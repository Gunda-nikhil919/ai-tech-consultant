"""LLM clients: Claude at the centre, with a deterministic mock for tests.

All calls flow through `complete_json` so usage, latency and cost are
logged in one place (usage_log) and evals can report real numbers.
Retries with exponential backoff handle 429/5xx/overloaded errors.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from app import config


@dataclass
class LLMResult:
    data: dict[str, Any]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    mocked: bool = False


class LLMClient(Protocol):
    name: str

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int | None = None,
        task: str = "generic",
        images: list[dict[str, Any]] | None = None,
    ) -> LLMResult: ...


class ClaudeClient:
    """Async Anthropic client with retries and JSON-mode extraction."""

    name = "claude"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        import anthropic

        self.model = model or config.LLM_MODEL
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key or config.ANTHROPIC_API_KEY
        )

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int | None = None,
        task: str = "generic",
        images: list[dict[str, Any]] | None = None,
    ) -> LLMResult:
        content: list[dict[str, Any]] = [{"type": "text", "text": user}]
        if images:
            # images: [{"media_type": "image/png", "data": "<b64>"}]
            blocks = [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": im["media_type"],
                        "data": im["data"],
                    },
                }
                for im in images
            ]
            content = blocks + content

        last_err: Exception | None = None
        for attempt in range(config.MAX_RETRIES + 1):
            started = time.perf_counter()
            try:
                resp = await self._client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens or config.LLM_MAX_TOKENS,
                    system=system,
                    messages=[{"role": "user", "content": content}],
                )
                latency = (time.perf_counter() - started) * 1000
                text = "".join(
                    b.text for b in resp.content if getattr(b, "type", "") == "text"
                )
                data = _extract_json(text)
                usage = getattr(resp, "usage", None)
                in_tok = getattr(usage, "input_tokens", 0) or 0
                out_tok = getattr(usage, "output_tokens", 0) or 0
                cost = config.cost_usd(self.model, in_tok, out_tok)
                _log_usage(task, self.model, in_tok, out_tok, cost, latency)
                return LLMResult(
                    data=data,
                    model=self.model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency,
                    cost_usd=cost,
                )
            except Exception as exc:  # noqa: BLE001 - surfaced after retries
                last_err = exc
                retryable = _is_retryable(exc)
                if attempt >= config.MAX_RETRIES or not retryable:
                    break
                await asyncio.sleep(min(2**attempt, 8))
        raise RuntimeError(
            f"LLM call failed after retries ({type(last_err).__name__}): {last_err}"
        )


class MockLLM:
    """Offline stand-in: extractive answers built from the evidence itself.

    Keeps the whole system runnable in tests/demos without a key. Clearly
    flagged in API responses (`model: mock`) so nobody mistakes it for a
    real Claude answer.
    """

    name = "mock"

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int | None = None,
        task: str = "generic",
        images: list[dict[str, Any]] | None = None,
    ) -> LLMResult:
        started = time.perf_counter()
        await asyncio.sleep(0)  # keep async contract
        if task == "vision":
            data = _mock_vision(user)
        else:
            data = _mock_qa(user)
        latency = (time.perf_counter() - started) * 1000
        _log_usage(task, "mock", len(user) // 4, len(json.dumps(data)) // 4, 0.0, latency)
        return LLMResult(data=data, model="mock", latency_ms=latency, mocked=True)


def _is_retryable(exc: Exception) -> bool:
    text = str(exc).lower()
    needles = ("429", "rate", "overloaded", "529", "500", "502", "503", "timeout", "timed out")
    return any(n in text for n in needles)


def _extract_json(text: str) -> dict[str, Any]:
    """Pull the first JSON object out of a model response (tolerates fences)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError(f"No JSON object found in model output: {text[:200]}")


def _mock_qa(user: str) -> dict[str, Any]:
    """Naive extractive QA over [Sn] evidence blocks (for offline tests)."""
    blocks = re.findall(
        r"\[S(\d+)\] TITLE: (.*?)\nURL: (.*?)\n(?:HEADING: (.*?)\n)?CONTENT:\s*(.*?)(?=\n\[S\d+\] TITLE:|\Z)",
        user,
        re.S,
    )
    question_match = re.search(r"QUESTION:\s*(.*?)\n", user, re.S)
    question = (question_match.group(1) if question_match else "").lower()
    q_terms = set(re.findall(r"[a-z0-9]+", question)) - {
        "the", "a", "an", "how", "do", "i", "to", "in", "for", "is", "and", "of", "what"
    }
    if not blocks:
        return {
            "status": "insufficient_evidence",
            "answer": "",
            "citations": [],
            "confidence": 0.0,
        }
    scored: list[tuple[float, int, str, str]] = []
    for num, title, url, heading, content in blocks:
        hay = f"{title} {heading} {content}".lower()
        score = sum(1 for t in q_terms if t in hay)
        scored.append((score, int(num), content.strip(), url))
    scored.sort(key=lambda x: -x[0])
    best_score, best_num, best_content, _ = scored[0]
    if best_score == 0:
        return {
            "status": "insufficient_evidence",
            "answer": "",
            "citations": [],
            "confidence": 0.0,
        }
    sentences = re.split(r"(?<=[.!?])\s+", best_content)
    picked = [s for s in sentences if any(t in s.lower() for t in q_terms)][:3]
    answer = " ".join(picked) if picked else best_content[:400]
    return {
        "status": "answered",
        "answer": answer,
        "citations": [f"S{best_num}"],
        "confidence": 0.5,
    }


def _mock_vision(user: str) -> dict[str, Any]:
    m = re.search(r"NEARBY TEXT:\s*(.*?)\s*(?:ALT TEXT:\s*(.*))?$", user, re.S | re.M)
    context = (m.group(1).strip() if m else "")[:300]
    alt = (m.group(2).strip() if m and m.group(2) else "")
    desc = alt or (f"Screenshot showing: {context}" if context else "Screenshot (no description available offline)")
    return {"description": desc, "uncertain": not alt}


def get_llm() -> LLMClient:
    if config.LLM_MOCK:
        return MockLLM()
    try:
        return ClaudeClient()
    except Exception as exc:  # missing package/key -> degrade loudly
        print(f"[llm] Claude init failed ({exc}); using mock client")
        return MockLLM()


def log_usage_sync(
    task: str, model: str, in_tok: int, out_tok: int, cost: float, latency_ms: float
) -> None:
    _log_usage(task, model, in_tok, out_tok, cost, latency_ms)


def _log_usage(
    task: str, model: str, in_tok: int, out_tok: int, cost: float, latency_ms: float
) -> None:
    from app.db import connect
    from datetime import datetime, timezone

    try:
        conn = connect()
        with conn:
            conn.execute(
                """
                INSERT INTO usage_log (ts, task, model, input_tokens, output_tokens,
                                       cost_usd, latency_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    task,
                    model,
                    in_tok,
                    out_tok,
                    cost,
                    latency_ms,
                ),
            )
        conn.close()
    except Exception:  # never fail a request because of logging
        pass
