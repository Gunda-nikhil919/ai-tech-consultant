"""Full pipeline: Meeting A -> artifacts -> approval; Meeting C -> changes."""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

os.environ["MTS_MOCK_LLM"] = "1"
os.environ["KNOWLEDGE_BRAIN_URL"] = os.environ.get(
    "KNOWLEDGE_BRAIN_URL", "http://localhost:8000"
)
_TMP = tempfile.mkdtemp(prefix="mts-test-")
os.environ["MTS_DB_PATH"] = str(Path(_TMP) / "mts.db")
os.environ["MTS_DATA_DIR"] = _TMP

from app.db import init_db
from app.models import TranscriptIn
from app.pipeline import approve, get_approval, run_pipeline

TRANSCRIPTS = Path(__file__).resolve().parent.parent / "transcripts"


def _load(name: str) -> str:
    return (TRANSCRIPTS / name).read_text(encoding="utf-8")


def _transcript(name: str, label: str) -> TranscriptIn:
    return TranscriptIn(label=label, meeting_date="2026-11-18", text=_load(name))


def test_full_pipeline_meeting_a():
    result = asyncio.run(
        run_pipeline(_transcript("meeting_a_website_improvements.md", "Meeting A"))
    )
    assert result.project_id.startswith("PRJ-")
    assert result.extraction.requirements, "extraction must produce requirements"
    assert result.feasibility, "every requirement gets a feasibility check"
    assert all(
        f.classification in (
            "existing_configuration", "existing_feature_limited",
            "custom_development", "needs_clarification",
        )
        for f in result.feasibility
    )
    assert result.scope.deliverables
    assert result.estimate.tasks
    assert result.estimate.total_likely_h >= result.estimate.total_low_h
    assert result.estimate.total_high_h >= result.estimate.total_likely_h
    assert result.proposal.executive_summary
    assert result.proposal.pricing.get("hourly_rate")
    assert result.change_report is None, "first meeting has no change report"


def test_followup_meeting_produces_change_report():
    first = asyncio.run(
        run_pipeline(_transcript("meeting_a_website_improvements.md", "Meeting A"))
    )
    follow = asyncio.run(
        run_pipeline(
            _transcript("meeting_c_followup_changes.md", "Meeting C"),
            followup_of_project=first.project_id,
        )
    )
    assert follow.project_id == first.project_id, "follow-up joins the project"
    assert follow.change_report is not None
    kinds = {i.kind for i in follow.change_report.items}
    assert "added" in kinds, "weekend filter should be added"
    assert "removed" in kinds, "sponsor pinning / blog should be removed"
    assert "out_of_scope" in kinds, "new work flagged for quotation"
    assert "unchanged" in kinds, "undiscussed baseline items stay unchanged"
    assert follow.change_report.summary


def test_approval_flow_and_gate():
    result = asyncio.run(
        run_pipeline(_transcript("meeting_b_ecommerce_workflow.md", "Meeting B"))
    )
    db = init_db()
    try:
        assert get_approval(db, result.project_id, "scope") is None, (
            "no approval before human acts"
        )
        # wrong version must fail
        try:
            approve(db, result.project_id, "scope", 99, "reviewer")
            raise AssertionError("should reject unknown version")
        except ValueError:
            pass
        approval = approve(db, result.project_id, "scope", 1, "maya@client.com")
        assert approval.approved_by == "maya@client.com"
        again = get_approval(db, result.project_id, "scope")
        assert again and again.version == 1
        # duplicate approval rejected
        try:
            approve(db, result.project_id, "scope", 1, "maya@client.com")
            raise AssertionError("duplicate approval should fail")
        except ValueError:
            pass
    finally:
        db.close()


def test_transcripts_exist_and_are_distinct():
    files = sorted(p.name for p in TRANSCRIPTS.glob("meeting_*.md"))
    assert len(files) == 3, files
    a = _load("meeting_a_website_improvements.md")
    c = _load("meeting_c_followup_changes.md")
    assert a != c
    assert "Follow-up" in c
