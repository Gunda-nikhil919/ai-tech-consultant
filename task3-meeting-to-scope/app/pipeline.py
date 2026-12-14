"""Pipeline: transcript -> extraction -> feasibility (via KB) -> scope ->
estimate -> proposal -> (optional) change report. Each stage validates its
input/output before the next stage runs."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from app import config
from app.db import connect, init_db
from app.models import (
    Approval,
    ChangeReport,
    Estimate,
    Extraction,
    FeasibilityResult,
    PipelineResult,
    Proposal,
    Requirement,
    ScopeDocument,
    TranscriptIn,
)
from agents import estimator, feasibility, proposal as proposal_agent
from agents.scope_builder import build_scope
from agents.transcript_analyst import extract_from_transcript
from scope_diff.differ import compare


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


async def run_pipeline(
    transcript: TranscriptIn,
    *,
    followup_of_project: str | None = None,
    hourly_rate: float | None = None,
) -> PipelineResult:
    """Run the full agent team on one transcript."""
    db = init_db()
    usage_parts: list[dict[str, Any]] = []
    try:
        # --- project / meeting setup -----------------------------------
        project_id = followup_of_project or _new_id("PRJ")
        if followup_of_project:
            row = db.execute(
                "SELECT id FROM projects WHERE id=?", (followup_of_project,)
            ).fetchone()
            if row is None:
                raise ValueError(f"project not found: {followup_of_project}")
            existing = db.execute(
                "SELECT id FROM meetings WHERE project_id=?", (project_id,)
            ).fetchall()
            is_followup = 1
        else:
            db.execute(
                "INSERT INTO projects (id, name, created_at, status) "
                "VALUES (?, ?, ?, 'extracting')",
                (project_id, transcript.label, _now()),
            )
            is_followup = 0
        meeting_id = _new_id("MTG")
        db.execute(
            "INSERT INTO meetings (id, project_id, label, meeting_date, "
            "is_followup, transcript, created_at) VALUES (?,?,?,?,?,?,?)",
            (meeting_id, project_id, transcript.label,
             transcript.meeting_date or _now()[:10],
             is_followup, transcript.text, _now()),
        )
        db.commit()

        # --- stage 1: staged transcript analysis ------------------------
        extraction, ex_usage = await extract_from_transcript(transcript.text)
        usage_parts.append(ex_usage)

        # --- stage 2: feasibility via Knowledge Brain API ---------------
        feas_results: list[FeasibilityResult] = await feasibility.check_all(
            extraction.requirements
        )

        # --- stage 3: scope ---------------------------------------------
        scope = await build_scope(extraction, feas_results)

        # --- stage 4: estimate ------------------------------------------
        estimate = await estimator.estimate(scope, feas_results)

        # --- stage 5: proposal ------------------------------------------
        prop = await proposal_agent.compose(
            scope, estimate, feas_results, hourly_rate=hourly_rate
        )

        # --- stage 6: change report when this is a follow-up ------------
        change_report: ChangeReport | None = None
        baseline_version: int | None = None
        if followup_of_project:
            base_row = db.execute(
                "SELECT data_json, version FROM artifacts "
                "WHERE project_id=? AND kind='extraction' AND version=1 "
                "ORDER BY id DESC LIMIT 1",
                (followup_of_project,),
            ).fetchone()
            approval = get_approval(db, project_id, "scope")
            baseline_version = approval.version if approval else 0
            if base_row:
                base_data = json.loads(base_row["data_json"])
                baseline_reqs = [Requirement(**r) for r in base_data.get("requirements", [])]
                change_report = compare(
                    baseline_reqs,
                    extraction,
                    baseline_version=baseline_version,
                    project_id=project_id,
                )

        # --- persist artifacts (versioned) ------------------------------
        version = _next_version(db, project_id)
        _save_artifact(db, project_id, meeting_id, "extraction", version, extraction.model_dump())
        _save_artifact(db, project_id, meeting_id, "scope", version, scope.model_dump())
        _save_artifact(db, project_id, meeting_id, "estimate", version, estimate.model_dump())
        _save_artifact(db, project_id, meeting_id, "proposal", version, prop.model_dump())
        if change_report is not None:
            _save_artifact(
                db, project_id, meeting_id, "change_report", version,
                change_report.model_dump(),
            )
        db.execute(
            "UPDATE projects SET status='drafted' WHERE id=?", (project_id,)
        )
        db.commit()

        return PipelineResult(
            project_id=project_id,
            meeting_id=meeting_id,
            extraction=extraction,
            feasibility=feas_results,
            scope=scope,
            estimate=estimate,
            proposal=prop,
            change_report=change_report,
            usage={"stages": usage_parts},
        )
    finally:
        db.close()


def _next_version(db, project_id: str) -> int:
    row = db.execute(
        "SELECT COALESCE(MAX(version), 0) AS v FROM artifacts WHERE project_id=?",
        (project_id,),
    ).fetchone()
    return int(row["v"]) + 1


def _save_artifact(db, project_id: str, meeting_id: str, kind: str,
                   version: int, data: dict) -> None:
    db.execute(
        "INSERT INTO artifacts (project_id, meeting_id, kind, version, "
        "data_json, created_at) VALUES (?,?,?,?,?,?)",
        (project_id, meeting_id, kind, version,
         json.dumps(data, ensure_ascii=False), _now()),
    )


def get_approval(db, project_id: str, artifact: str) -> Approval | None:
    row = db.execute(
        "SELECT * FROM approvals WHERE project_id=? AND artifact=? "
        "ORDER BY version DESC LIMIT 1",
        (project_id, artifact),
    ).fetchone()
    if not row:
        return None
    return Approval(
        version=row["version"],
        approved_by=row["approved_by"],
        approved_at=row["approved_at"],
        artifact=row["artifact"],  # type: ignore[arg-type]
    )


def approve(db, project_id: str, artifact: str, version: int,
            approved_by: str, notes: str = "") -> Approval:
    """Human approval gate: records who approved which version."""
    art = db.execute(
        "SELECT 1 FROM artifacts WHERE project_id=? AND kind=? AND version=?",
        (project_id, artifact, version),
    ).fetchone()
    if art is None:
        raise ValueError(f"artifact {artifact} v{version} not found")
    try:
        db.execute(
            "INSERT INTO approvals (project_id, artifact, version, "
            "approved_by, approved_at, notes) VALUES (?,?,?,?,?,?)",
            (project_id, artifact, version, approved_by, _now(), notes),
        )
        db.commit()
    except sqlite3.IntegrityError:
        raise ValueError("already approved")
    return Approval(
        version=version, approved_by=approved_by,
        approved_at=_now(), artifact=artifact,  # type: ignore[arg-type]
    )
