"""Scope diff: added / modified / removed / unchanged / out-of-scope."""
from __future__ import annotations

from app.models import Extraction, Requirement
from scope_diff.differ import compare, similarity


def req(rid: str, desc: str, priority: str = "should-have") -> Requirement:
    return Requirement(
        id=rid, description=desc, source="meeting", status="confirmed",
        priority=priority,  # type: ignore[arg-type]
    )


BASELINE = [
    req("REQ-001", "Improve search relevance so customers find the right business on the first page"),
    req("REQ-002", "Add category, neighborhood and price range filters to search", "must-have"),
    req("REQ-003", "Fix mobile map pin tap behavior so first tap opens the listing"),
    req("REQ-004", "Add zero-result search analytics dashboard"),
    req("REQ-005", "Preserve sponsor pinning positions in search results"),
]


def test_similarity():
    assert similarity("add weekend events filter", "add a weekend events filter") > 0.8
    assert similarity("add weekend events filter", "change the color palette") < 0.2


def test_added_and_out_of_scope():
    ext = Extraction(requirements=[
        req("REQ-001", "Add weekend events filter overlapping Saturday and Sunday"),
    ])
    report = compare(BASELINE, ext, baseline_version=1, project_id="PRJ-x")
    kinds = [(i.kind, i.requirement_id) for i in report.items]
    assert ("added", "REQ-001") in kinds
    assert ("out_of_scope", "REQ-001") in kinds
    # baseline items not mentioned stay unchanged (silence != removal)
    unchanged = [i for i in report.items if i.kind == "unchanged"]
    assert any(i.requirement_id == "REQ-005" for i in unchanged)


def test_modified_detection():
    ext = Extraction(requirements=[
        req("REQ-001", "Improve search relevance so customers find the right business on page one of results", "must-have"),
    ])
    report = compare(BASELINE, ext, baseline_version=1, project_id="P")
    mod = [i for i in report.items if i.kind == "modified"]
    assert mod and mod[0].requirement_id == "REQ-001"
    assert "priority" in mod[0].detail or "description" in mod[0].detail


def test_removed_detection():
    ext = Extraction(removals=["Drop sponsor pinning positions from search results"])
    report = compare(BASELINE, ext, baseline_version=1, project_id="P")
    rem = [i for i in report.items if i.kind == "removed"]
    assert rem and rem[0].requirement_id == "REQ-005"


def test_unchanged_when_no_delta():
    ext = Extraction(requirements=[r.model_copy() for r in BASELINE])
    report = compare(BASELINE, ext, baseline_version=2, project_id="P")
    assert not any(i.kind in ("added", "modified", "removed") for i in report.items)
    assert report.summary.startswith("vs baseline v2: +0 added")


def test_baseline_only_changes_never_happen():
    """An empty follow-up extraction must not mark everything removed."""
    report = compare(BASELINE, Extraction(), baseline_version=1, project_id="P")
    assert not any(i.kind == "removed" for i in report.items)
    assert sum(1 for i in report.items if i.kind == "unchanged") == len(BASELINE)
