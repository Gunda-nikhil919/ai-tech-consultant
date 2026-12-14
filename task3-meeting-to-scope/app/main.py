"""Meeting to Scope API + minimal Screen-3 UI.

Run: uvicorn app.main:app --port 8010
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from app import config
from app.db import init_db
from app.models import PipelineResult, TranscriptIn
from app.pipeline import approve, get_approval, run_pipeline

app = FastAPI(
    title="Meeting to Scope API",
    version="0.1.0",
    description="Transcript -> requirements -> feasibility (via Knowledge "
                "Brain) -> scope -> estimate -> proposal, with human approval.",
)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

if config.API_KEY:
    @app.middleware("http")
    async def key_gate(request: Request, call_next):
        if request.url.path in ("/health", "/docs", "/openapi.json"):
            return await call_next(request)
        if request.headers.get("X-API-Key") != config.API_KEY:
            return JSONResponse(status_code=401, content={"detail": "bad key"})
        return await call_next(request)


@app.get("/health")
async def health():
    from app.knowledge_client import health as kb_health
    from agents.llm import get_llm

    llm = get_llm()
    return {
        "status": "ok",
        "llm": "mock" if llm.name == "mock" else f"claude:{config.LLM_MODEL}",
        "knowledge_brain": "ok" if await kb_health() else "unreachable",
    }


@app.post("/pipeline/run", response_model=PipelineResult)
async def pipeline_run(transcript: TranscriptIn,
                       followup_of: str | None = None,
                       hourly_rate: float | None = None):
    try:
        return await run_pipeline(
            transcript, followup_of_project=followup_of,
            hourly_rate=hourly_rate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/projects")
async def list_projects():
    db = init_db()
    try:
        rows = db.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM meetings m WHERE m.project_id=p.id) "
            "AS meetings FROM projects p ORDER BY created_at DESC"
        ).fetchall()
        out = []
        for r in rows:
            appr = get_approval(db, r["id"], "scope")
            out.append(
                {
                    "id": r["id"],
                    "name": r["name"],
                    "created_at": r["created_at"],
                    "status": r["status"],
                    "meetings": r["meetings"],
                    "scope_approval": (
                        {"version": appr.version, "by": appr.approved_by,
                         "at": appr.approved_at} if appr else None
                    ),
                }
            )
        return out
    finally:
        db.close()


@app.get("/projects/{project_id}")
async def project_detail(project_id: str):
    db = init_db()
    try:
        proj = db.execute(
            "SELECT * FROM projects WHERE id=?", (project_id,)
        ).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="not found")
        meetings = db.execute(
            "SELECT id, label, meeting_date, is_followup, created_at "
            "FROM meetings WHERE project_id=? ORDER BY created_at",
            (project_id,),
        ).fetchall()
        artifacts = db.execute(
            "SELECT kind, version, created_at, data_json FROM artifacts "
            "WHERE project_id=? ORDER BY version, id",
            (project_id,),
        ).fetchall()
        grouped: dict[str, list[dict]] = {}
        for a in artifacts:
            grouped.setdefault(a["kind"], []).append(
                {"version": a["version"], "created_at": a["created_at"],
                 "data": json.loads(a["data_json"])}
            )
        approvals = db.execute(
            "SELECT artifact, version, approved_by, approved_at FROM approvals "
            "WHERE project_id=?",
            (project_id,),
        ).fetchall()
        return {
            "project": dict(proj),
            "meetings": [dict(m) for m in meetings],
            "artifacts": grouped,
            "approvals": [dict(a) for a in approvals],
        }
    finally:
        db.close()


@app.post("/projects/{project_id}/approve")
async def approve_artifact(project_id: str, request: Request):
    body = await request.json()
    artifact = body.get("artifact", "scope")
    version = int(body.get("version", 1))
    approved_by = str(body.get("approved_by", "reviewer")).strip() or "reviewer"
    if not approved_by:
        raise HTTPException(status_code=400, detail="approved_by required")
    db = init_db()
    try:
        return dict(approve(db, project_id, artifact, version, approved_by,
                            str(body.get("notes", ""))))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        db.close()


@app.get("/transcripts")
async def list_transcripts():
    out = []
    d = config.TRANSCRIPTS_DIR
    if d.exists():
        for p in sorted(d.glob("*.md")):
            out.append({"file": p.name, "bytes": p.stat().st_size})
    return out


@app.get("/usage")
async def usage():
    db = init_db()
    try:
        rows = db.execute(
            "SELECT task, model, COUNT(*) calls, SUM(input_tokens) in_tok, "
            "SUM(output_tokens) out_tok, SUM(cost_usd) cost, "
            "AVG(latency_ms) avg_ms FROM usage_log GROUP BY task, model"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()


# --- Screen 3 UI -----------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def ui():
    html_path = Path(__file__).parent / "ui.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))
