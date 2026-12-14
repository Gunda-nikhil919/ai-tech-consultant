"""API routes: /query, /ingestion/*, /escalations*, /health, /stats."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException

from app import config
from app.db import connect, init_db
from app.models import (
    Escalation,
    EscalationCreate,
    EscalationResolve,
    HealthResponse,
    IngestionRunRequest,
    IngestionRunStatus,
    QueryRequest,
    QueryResponse,
    Source,
)
from app.llm import get_llm
from retrieval.rag import answer_question
from retrieval.search import get_index
from retrieval.store import add_expert_answer, stats as store_stats

router = APIRouter()

# --- background ingestion state --------------------------------------------
_current_run: dict = {"run_id": None, "status": "idle", "mode": "-", "task": None}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- Query -----------------------------------------------------------------
@router.post("/query", response_model=QueryResponse, tags=["query"])
async def query(req: QueryRequest) -> QueryResponse:
    """Answer a question from the knowledge base with citations.

    status:
      answered               -> grounded answer with sources
      insufficient_evidence  -> knowledge base lacks an answer; needs_human=true
      error                  -> dependency failure (e.g. LLM down)
    """
    return await answer_question(req)


# --- Ingestion -------------------------------------------------------------
async def _run_ingestion_bg(mode: str, budget: int) -> None:
    from ingestion.crawler import run_ingestion

    _current_run["status"] = "running"
    _current_run["mode"] = mode
    try:
        report = await run_ingestion(mode=mode, budget=budget)
        _current_run["status"] = "done"
        _current_run["report"] = report.to_dict()
    except Exception as exc:  # noqa: BLE001
        _current_run["status"] = "failed"
        _current_run["report"] = {"error": str(exc)}
    finally:
        # Rebuild the search index so new/removed content is live.
        conn = init_db()
        try:
            n = get_index().rebuild(conn)
            _current_run["chunks_indexed"] = n
        finally:
            conn.close()


@router.post("/ingestion/run", response_model=IngestionRunStatus, tags=["ingestion"])
async def ingestion_run(
    req: IngestionRunRequest, background: BackgroundTasks
) -> IngestionRunStatus:
    if _current_run["status"] == "running":
        raise HTTPException(status_code=409, detail="ingestion already running")
    _current_run.update(
        {"status": "running", "mode": req.mode, "report": None, "run_id": None}
    )
    background.add_task(_run_ingestion_bg, req.mode, req.budget)
    return IngestionRunStatus(
        run_id=None,
        mode=req.mode,
        status="running",
        pages=_page_counts(),
        started_at=_now(),
    )


def _page_counts() -> dict[str, int]:
    conn = init_db()
    try:
        from ingestion import manifest as mf

        return mf.status_counts(conn)
    finally:
        conn.close()


@router.get("/ingestion/status", response_model=IngestionRunStatus, tags=["ingestion"])
async def ingestion_status() -> IngestionRunStatus:
    conn = init_db()
    try:
        pages = _page_counts()
        row = conn.execute(
            "SELECT id, mode, status, started_at, finished_at, report_json "
            "FROM ingestion_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    if row is None and _current_run["status"] == "idle":
        return IngestionRunStatus(
            run_id=None, mode="-", status="idle", pages=pages
        )
    report = None
    if row and row["report_json"]:
        report = json.loads(row["report_json"])
    elif _current_run.get("report"):
        report = _current_run["report"]
    status = _current_run["status"] if _current_run["status"] == "running" else (
        row["status"] if row else "idle"
    )
    return IngestionRunStatus(
        run_id=row["id"] if row else _current_run.get("run_id"),
        mode=(row["mode"] if row else _current_run.get("mode", "-")),
        status=status if status in ("running", "done", "failed") else "idle",
        pages=pages,
        report=report,
        started_at=row["started_at"] if row else None,
        finished_at=row["finished_at"] if row else None,
    )


# --- Escalations -----------------------------------------------------------
@router.post("/escalations", response_model=Escalation, tags=["escalations"])
async def create_escalation(req: EscalationCreate) -> Escalation:
    conn = init_db()
    try:
        cur = conn.execute(
            "INSERT INTO escalations (question, evidence_json, reason, created_at) "
            "VALUES (?, ?, ?, ?)",
            (
                req.question,
                json.dumps([s.model_dump() for s in req.evidence]),
                req.reason or "insufficient_evidence",
                _now(),
            ),
        )
        conn.commit()
        esc_id = int(cur.lastrowid)
        row = conn.execute(
            "SELECT * FROM escalations WHERE id=?", (esc_id,)
        ).fetchone()
    finally:
        conn.close()
    return _row_to_escalation(row)


@router.get("/escalations", response_model=list[Escalation], tags=["escalations"])
async def list_escalations(status: str = "open") -> list[Escalation]:
    conn = init_db()
    try:
        rows = conn.execute(
            "SELECT * FROM escalations WHERE status=? ORDER BY id DESC",
            (status,),
        ).fetchall()
    finally:
        conn.close()
    return [_row_to_escalation(r) for r in rows]


@router.post(
    "/escalations/{esc_id}/resolve", response_model=Escalation, tags=["escalations"]
)
async def resolve_escalation(esc_id: int, req: EscalationResolve) -> Escalation:
    """Expert answer flows back into memory as a versioned knowledge record
    (Step 1.10): stored as a retrievable chunk immediately."""
    conn = init_db()
    try:
        row = conn.execute(
            "SELECT * FROM escalations WHERE id=?", (esc_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="escalation not found")
        if row["status"] == "resolved":
            raise HTTPException(status_code=409, detail="already resolved")
        conn.execute(
            "UPDATE escalations SET status='resolved', answer=?, answered_by=?, "
            "resolved_at=? WHERE id=?",
            (req.answer, req.answered_by, _now(), esc_id),
        )
        conn.commit()

        # Make the answer searchable: embed + store as expert chunk.
        from retrieval.embed import get_embedder

        embedder = get_embedder()
        question = row["question"]
        vec = embedder.embed([f"{question}\n{req.answer}"])[0]
        add_expert_answer(
            conn,
            escalation_id=esc_id,
            question=question,
            answer=req.answer,
            embedding=vec,
            embed_model=embedder.name,
        )
        get_index().rebuild(conn)
        row = conn.execute(
            "SELECT * FROM escalations WHERE id=?", (esc_id,)
        ).fetchone()
    finally:
        conn.close()
    return _row_to_escalation(row)


def _row_to_escalation(row) -> Escalation:
    evidence = [Source(**s) for s in json.loads(row["evidence_json"] or "[]")]
    return Escalation(
        id=row["id"],
        question=row["question"],
        evidence=evidence,
        reason=row["reason"],
        status=row["status"],
        answer=row["answer"],
        answered_by=row["answered_by"],
        created_at=row["created_at"],
        resolved_at=row["resolved_at"],
    )


# --- Health / stats --------------------------------------------------------
@router.get("/health", response_model=HealthResponse, tags=["meta"])
async def health() -> HealthResponse:
    conn = init_db()
    try:
        s = store_stats(conn)
    finally:
        conn.close()
    llm = get_llm()
    llm_label = f"mock" if llm.name == "mock" else f"claude:{getattr(llm, 'model', '?')}"
    from retrieval.embed import get_embedder

    degraded = s["chunks"] == 0 or not get_index().ready
    return HealthResponse(
        status="degraded" if degraded else "ok",
        llm=llm_label,
        embedder=get_embedder().name,
        chunks=s["chunks"],
        articles=s["articles"],
    )


@router.post("/index/rebuild", tags=["meta"])
async def rebuild_index() -> dict:
    """Rebuild the in-memory search index (call after external ingestion)."""
    conn = init_db()
    try:
        n = get_index().rebuild(conn)
    finally:
        conn.close()
    return {"chunks_indexed": n, "ready": get_index().ready}


@router.get("/stats", tags=["meta"])
async def stats_endpoint() -> dict:
    conn = init_db()
    try:
        s = store_stats(conn)
        usage = conn.execute(
            "SELECT task, model, COUNT(*) AS calls, "
            "SUM(input_tokens) AS in_tok, SUM(output_tokens) AS out_tok, "
            "SUM(cost_usd) AS cost, AVG(latency_ms) AS avg_latency_ms "
            "FROM usage_log GROUP BY task, model"
        ).fetchall()
    finally:
        conn.close()
    return {
        "storage": s,
        "usage": [dict(u) for u in usage],
        "index_ready": get_index().ready,
        "index_chunks": len(get_index().chunks),
    }
