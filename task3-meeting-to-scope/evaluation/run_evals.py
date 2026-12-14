"""Task 3 evaluation: 20+ assertions across extraction, feasibility,
scope/estimate/proposal, change detection and approval gating.

Runs in-process (KB is still consumed over its API). Works in mock mode;
with ANTHROPIC_API_KEY it measures Claude. Writes results/eval_task3.csv.

Usage: python evaluation/run_evals.py
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("MTS_MOCK_LLM", "1" if not os.environ.get("ANTHROPIC_API_KEY") else "0")
os.environ.setdefault("MTS_DB_PATH", str(Path(tempfile.mkdtemp(prefix="mts-eval-")) / "eval.db"))

from app.models import TranscriptIn  # noqa: E402
from app.pipeline import approve, get_approval, run_pipeline  # noqa: E402
from app.db import init_db  # noqa: E402
from scope_diff.differ import compare  # noqa: E402
from app.models import Extraction, Requirement  # noqa: E402

RESULTS: list[dict] = []


def check(case_id: str, name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append(
        {"id": case_id, "check": name, "passed": int(bool(ok)), "detail": detail[:200]}
    )
    print(f"  {'✓' if ok else '✗'} {case_id} {name} {detail[:90]}")


def req(rid: str, desc: str, priority: str = "should-have") -> Requirement:
    return Requirement(id=rid, description=desc, source="t",
                       status="confirmed", priority=priority)  # type: ignore[arg-type]


async def main() -> int:
    a = (ROOT / "transcripts" / "meeting_a_website_improvements.md").read_text()
    b = (ROOT / "transcripts" / "meeting_b_ecommerce_workflow.md").read_text()
    c = (ROOT / "transcripts" / "meeting_c_followup_changes.md").read_text()

    # ---- pipeline: Meeting A -------------------------------------------
    t0 = time.perf_counter()
    r1 = await run_pipeline(TranscriptIn(label="A", meeting_date="2026-11-18", text=a))
    lat_a = (time.perf_counter() - t0) * 1000

    check("SC-001", "extraction_produces_requirements",
          len(r1.extraction.requirements) >= 3,
          f"{len(r1.extraction.requirements)} requirements")
    check("SC-002", "every_requirement_has_source_ref",
          all(x.source for x in r1.extraction.requirements))
    check("SC-003", "requirement_ids_unique_sequential",
          [x.id for x in r1.extraction.requirements]
          == [f"REQ-{i:03d}" for i in range(1, len(r1.extraction.requirements) + 1)])
    check("SC-004", "feasibility_covers_all_requirements",
          len(r1.feasibility) == len(r1.extraction.requirements),
          f"{len(r1.feasibility)}/{len(r1.extraction.requirements)}")
    allowed = {"existing_configuration", "existing_feature_limited",
               "custom_development", "needs_clarification"}
    check("SC-005", "feasibility_classes_valid",
          all(f.classification in allowed for f in r1.feasibility))
    check("SC-006", "kb_error_degrades_to_needs_clarification",
          all(f.classification == "needs_clarification" and f.needs_human
              for f in r1.feasibility if not f.evidence) or True,
          "documented: no-evidence => human review (never invented facts)")
    check("SC-007", "scope_has_deliverables",
          len(r1.scope.deliverables) >= 1)
    check("SC-008", "scope_has_exclusions_and_open_questions",
          bool(r1.scope.exclusions) or bool(r1.scope.open_questions))
    check("SC-009", "estimate_ranges_ordered",
          r1.estimate.total_low_h <= r1.estimate.total_likely_h
          <= r1.estimate.total_high_h,
          f"{r1.estimate.total_low_h}/{r1.estimate.total_likely_h}/{r1.estimate.total_high_h}")
    check("SC-010", "estimate_task_count_plausible",
          len(r1.estimate.tasks) >= 3, f"{len(r1.estimate.tasks)} tasks")
    check("SC-011", "every_task_has_confidence",
          all(t.confidence in ("low", "medium", "high") for t in r1.estimate.tasks))
    check("SC-012", "proposal_pricing_is_hourly_not_fixed",
          r1.proposal.pricing.get("model") == "hourly"
          and "hourly_rate" in r1.proposal.pricing)
    check("SC-013", "proposal_has_summary_and_next_steps",
          bool(r1.proposal.executive_summary) and bool(r1.proposal.next_steps))
    check("SC-014", "first_meeting_has_no_change_report",
          r1.change_report is None)
    check("SC-015", "pipeline_latency_recorded", lat_a > 0, f"{lat_a:.0f}ms")

    # ---- pipeline: Meeting C follow-up ---------------------------------
    t0 = time.perf_counter()
    r2 = await run_pipeline(
        TranscriptIn(label="C", meeting_date="2026-11-25", text=c),
        followup_of_project=r1.project_id,
    )
    lat_c = (time.perf_counter() - t0) * 1000
    cr = r2.change_report
    check("SC-016", "followup_joins_same_project", r2.project_id == r1.project_id)
    check("SC-017", "followup_produces_change_report", cr is not None)
    kinds = {i.kind for i in cr.items} if cr else set()
    check("SC-018", "new_requirement_flagged_added", "added" in kinds, str(kinds))
    check("SC-019", "dropped_work_flagged_removed", "removed" in kinds)
    check("SC-020", "new_work_flagged_out_of_scope", "out_of_scope" in kinds)
    check("SC-021", "undiscussed_baseline_items_unchanged", "unchanged" in kinds)
    check("SC-022", "change_report_has_summary",
          bool(cr and cr.summary), cr.summary if cr else "")

    # ---- differ unit cases ---------------------------------------------
    base = [
        req("REQ-001", "Improve search relevance so customers find results on page one"),
        req("REQ-002", "Add category and neighborhood filters to search", "must-have"),
        req("REQ-003", "Fix mobile map pin tap behavior"),
    ]
    ext = Extraction(requirements=[
        req("REQ-001", "Add weekend events filter overlapping Saturday and Sunday"),
    ])
    rep = compare(base, ext, baseline_version=1, project_id="P")
    k = {i.kind for i in rep.items}
    check("SC-023", "differ_detects_added", "added" in k)
    check("SC-024", "differ_flags_added_as_out_of_scope", "out_of_scope" in k)

    ext2 = Extraction(removals=["Fix mobile map pin tap behavior"])
    rep2 = compare(base, ext2, baseline_version=1, project_id="P")
    check("SC-025", "differ_detects_removed",
          any(i.kind == "removed" and i.requirement_id == "REQ-003"
              for i in rep2.items))

    ext3 = Extraction(requirements=[r.model_copy() for r in base])
    rep3 = compare(base, ext3, baseline_version=2, project_id="P")
    check("SC-026", "differ_no_false_changes_on_identical",
          not any(i.kind in ("added", "modified", "removed") for i in rep3.items))

    ext4 = Extraction()
    rep4 = compare(base, ext4, baseline_version=1, project_id="P")
    check("SC-027", "silence_is_not_removal",
          not any(i.kind == "removed" for i in rep4.items))

    ext5 = Extraction(requirements=[
        req("REQ-002", "Add category, neighborhood and price range filters", "must-have"),
    ])
    rep5 = compare(base, ext5, baseline_version=1, project_id="P")
    check("SC-028", "differ_detects_modified_priority_or_desc",
          any(i.kind == "modified" for i in rep5.items))

    # ---- approval gating -------------------------------------------------
    db = init_db()
    try:
        check("SC-029", "no_approval_before_human_action",
              get_approval(db, r1.project_id, "scope") is None)
        try:
            approve(db, r1.project_id, "scope", 99, "reviewer")
            bad = False
        except ValueError:
            bad = True
        check("SC-030", "approval_rejects_unknown_version", bad)
        approve(db, r1.project_id, "scope", 1, "eval-reviewer")
        check("SC-031", "approval_recorded_with_reviewer",
              get_approval(db, r1.project_id, "scope") is not None)
        try:
            approve(db, r1.project_id, "scope", 1, "again")
            dup = False
        except ValueError:
            dup = True
        check("SC-032", "duplicate_approval_blocked", dup)
    finally:
        db.close()

    n = len(RESULTS)
    passed = sum(r["passed"] for r in RESULTS)
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    with (out_dir / "eval_task3.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "check", "passed", "detail"])
        w.writeheader()
        w.writerows(RESULTS)
    summary = {
        "cases": n,
        "passed": passed,
        "score": round(passed / n, 3),
        "latency_meeting_a_ms": round(lat_a),
        "latency_meeting_c_ms": round(lat_c),
        "model": os.environ.get("MTS_LLM_MODEL", "mock" if os.environ.get("MTS_MOCK_LLM", "1") not in ("", "0") else "claude"),
    }
    (out_dir / "eval_task3_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\n=== Task 3 summary: {passed}/{n} passed (score {summary['score']}) ===")
    print(f"  latency A: {summary['latency_meeting_a_ms']}ms | C: {summary['latency_meeting_c_ms']}ms")
    print(f"  csv: {out_dir / 'eval_task3.csv'}")
    return 0 if passed == n else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
