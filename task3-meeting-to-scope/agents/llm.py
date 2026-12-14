"""Claude access for Task 3 agents: one client, usage logging, mock mode."""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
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


@dataclass
class UsageTracker:
    calls: list[dict[str, Any]] = field(default_factory=list)

    def add(self, task: str, r: LLMResult) -> None:
        self.calls.append(
            {
                "task": task,
                "model": r.model,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "cost_usd": r.cost_usd,
                "latency_ms": r.latency_ms,
            }
        )

    def totals(self) -> dict[str, Any]:
        return {
            "calls": len(self.calls),
            "input_tokens": sum(c["input_tokens"] for c in self.calls),
            "output_tokens": sum(c["output_tokens"] for c in self.calls),
            "cost_usd": round(sum(c["cost_usd"] for c in self.calls), 5),
            "latency_ms_total": round(sum(c["latency_ms"] for c in self.calls), 1),
            "by_task": {
                t: sum(1 for c in self.calls if c["task"] == t)
                for t in {c["task"] for c in self.calls}
            },
        }


class LLMClient(Protocol):
    name: str

    async def complete_json(
        self, *, system: str, user: str, task: str, max_tokens: int | None = None
    ) -> LLMResult: ...


class ClaudeClient:
    name = "claude"

    def __init__(self) -> None:
        import anthropic

        self.model = config.LLM_MODEL
        self._client = anthropic.AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)

    async def complete_json(
        self, *, system: str, user: str, task: str, max_tokens: int | None = None
    ) -> LLMResult:
        last: Exception | None = None
        for attempt in range(3):
            started = time.perf_counter()
            try:
                resp = await self._client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens or config.LLM_MAX_TOKENS,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                )
                latency = (time.perf_counter() - started) * 1000
                text = "".join(
                    b.text for b in resp.content if getattr(b, "type", "") == "text"
                )
                data = extract_json(text)
                in_tok = getattr(resp.usage, "input_tokens", 0)
                out_tok = getattr(resp.usage, "output_tokens", 0)
                cost = config.cost_usd(self.model, in_tok, out_tok)
                _persist_usage(task, self.model, in_tok, out_tok, cost, latency)
                return LLMResult(data, self.model, in_tok, out_tok, latency, cost)
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt == 2 or not _retryable(exc):
                    break
                await asyncio.sleep(2**attempt)
        raise RuntimeError(f"LLM failed: {last}")


class MockLLM:
    """Offline deterministic responses per task (tests + no-key demos)."""

    name = "mock"

    async def complete_json(
        self, *, system: str, user: str, task: str, max_tokens: int | None = None
    ) -> LLMResult:
        started = time.perf_counter()
        await asyncio.sleep(0)
        handler = _MOCKS.get(task, _mock_generic)
        data = handler(user)
        latency = (time.perf_counter() - started) * 1000
        _persist_usage(task, "mock", len(user) // 4, len(json.dumps(data)) // 4, 0, latency)
        return LLMResult(data, "mock", latency_ms=latency, mocked=True)


def extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError(f"no JSON in output: {text[:180]}")


def _retryable(exc: Exception) -> bool:
    return bool(re.search(r"429|529|500|503|overloaded|rate", str(exc), re.I))


def _persist_usage(
    task: str, model: str, i: int, o: int, cost: float, latency: float
) -> None:
    try:
        from app.db import connect
        from datetime import datetime, timezone

        conn = connect()
        with conn:
            conn.execute(
                "INSERT INTO usage_log (ts, task, model, input_tokens, "
                "output_tokens, cost_usd, latency_ms) VALUES (?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    task, model, i, o, cost, latency,
                ),
            )
        conn.close()
    except Exception:
        pass


# --- mock handlers ---------------------------------------------------------
def _req(desc: str, rid: str = "REQ-001") -> dict[str, Any]:
    return {
        "id": rid,
        "description": desc,
        "source": "mock",
        "status": "confirmed",
        "priority": "should-have",
        "client_requested": True,
        "acceptance_criteria": f"{desc} works as demonstrated",
        "dependencies": [],
        "estimate_status": "not_estimated",
    }


def _mock_extract(user: str) -> dict[str, Any]:
    reqs: list[dict[str, Any]] = []
    removals: list[str] = []
    constraints: list[str] = []
    n = 0
    for line in user.split("\n"):
        # "[turn N] Speaker: text" — keep only what follows the speaker.
        m = re.match(r"^\[turn \d+\]\s*[^:]+:\s*(.*)$", line)
        desc = (m.group(1) if m else line).strip()
        if not desc:
            continue
        low = desc.lower()
        # Removals first: confirmation questions ("so X is no longer...?")
        # carry removal signal — check before the question guard below.
        if any(k in low for k in (
            "drop ", "drops", "scrap", "no longer", "remove ",
            "cancel the", "not needed", "cut the", "is done", "excluded",
        )):
            for sent in re.split(r"(?<=[.!?])\s+", desc):
                if any(k in sent.lower() for k in (
                    "drop", "scrap", "no longer", "remove",
                    "cancel the", "not needed", "cut ", "is done", "excluded",
                )) and len(sent) > 12:
                    removals.append(sent[:200])
            continue
        # Questions are not requirements (consultant clarifications etc.)
        if desc.rstrip().endswith("?"):
            continue
        # Deadlines/budget are constraints, not feature requirements.
        if any(k in low for k in (
            "deadline", "timeline", "live by", "budget", "thousand",
            "partner announcement", "ceiling",
        )):
            constraints.append(desc[:200])
            continue
        if any(k in low for k in (
            "we want", "we need", "should be able", "must",
            "add it", "please add", "we'd like", "add a", "add the",
            "add an", "add filters", "and add", "we'd want",
        )):
            n += 1
            reqs.append(_req(desc[:200], f"REQ-{n:03d}"))
    if not reqs:
        reqs.append(_req("Extracted requirement (mock fallback)"))
    return {
        "requirements": reqs,
        "decisions": ["mock decision: proceed with proposal"],
        "removals": removals,
        "constraints": constraints or ["budget not discussed"],
        "open_questions": ["confirm acceptance criteria"],
        "commitments": [],
    }


def _mock_feasibility(user: str) -> dict[str, Any]:
    return {
        "classification": "custom_development",
        "evidence": "",
        "source_url": "",
        "note": "mock: KB not consulted",
        "needs_human": True,
    }


def _mock_scope(user: str) -> dict[str, Any]:
    return {
        "objective": "Deliver the agreed website improvements",
        "problem": "Client needs measurable improvements discussed in the meeting",
        "solution": "Phased delivery of confirmed requirements with acceptance checks",
        "deliverables": [
            {"name": "Implementation", "description": "Confirmed requirements shipped",
             "acceptance_criteria": "Each requirement verified against its criteria"}
        ],
        "exclusions": ["Third-party fees", "Content writing"],
        "assumptions": ["Existing plan remains active during the work"],
        "dependencies": ["Client feedback within 2 business days"],
        "client_responsibilities": ["Provide access and sample content"],
        "open_questions": ["Final priority order"],
        "risks": ["Scope creep from unlisted requests"],
    }


def _mock_estimate(user: str) -> dict[str, Any]:
    return {
        "tasks": [
            {"task": "Requirements & design", "requirement_ids": [],
             "low_h": 2, "likely_h": 3, "high_h": 5,
             "assumptions": "mock", "confidence": "medium"},
            {"task": "Implementation", "requirement_ids": [],
             "low_h": 6, "likely_h": 10, "high_h": 16,
             "assumptions": "mock", "confidence": "low"},
            {"task": "Testing & deployment", "requirement_ids": [],
             "low_h": 2, "likely_h": 4, "high_h": 7,
             "assumptions": "mock", "confidence": "medium"},
        ]
    }


def _mock_proposal(user: str) -> dict[str, Any]:
    return {
        "title": "Project Proposal (mock)",
        "executive_summary": "We will deliver the discussed improvements in phased milestones.",
        "scope_summary": "Confirmed requirements from the client meeting.",
        "timeline_weeks": 4,
        "pricing": {"model": "hourly", "note": "see estimate for hours"},
        "next_steps": "Review scope, confirm priorities, sign off to start.",
    }


def _mock_generic(user: str) -> dict[str, Any]:
    return {"ok": True}


_MOCKS = {
    "transcript_extraction": _mock_extract,
    "feasibility": _mock_feasibility,
    "scope": _mock_scope,
    "estimate": _mock_estimate,
    "proposal": _mock_proposal,
}


def get_llm() -> LLMClient:
    if config.LLM_MOCK:
        return MockLLM()
    try:
        return ClaudeClient()
    except Exception as exc:  # pragma: no cover
        print(f"[mts] Claude init failed ({exc}); mock mode")
        return MockLLM()
