"""Scope Agent: turns extraction + feasibility into a scope of work.

Key rule: feasibility findings shape the solution — items the product
already supports become configuration tasks (cheaper), not custom code.
Unclear items stay in open questions; they never silently become
commitments.
"""
from __future__ import annotations

from app.models import (
    Extraction,
    FeasibilityResult,
    Requirement,
    ScopeDeliverable,
    ScopeDocument,
)
from agents.llm import get_llm

SYSTEM = """You are a scope-of-work author for a software consultancy.

Build a scope document from the meeting extraction and feasibility results.

Rules:
- Include ONLY confirmed or clearly stated requirements as commitments.
- Items classified existing_configuration become "configure existing
  feature" deliverables, not custom builds — say so explicitly.
- Items needing clarification go to open_questions, NOT deliverables.
- Never convert an unclear statement into a commitment.
- Exclusions must list what was explicitly not discussed or declined.
- Acceptance criteria must be testable ("client can filter results by X"),
  not vague ("improve search").

Return ONLY JSON:
{"objective": "...", "problem": "...", "solution": "...",
 "deliverables": [{"name","description","acceptance_criteria"}],
 "exclusions": [...], "assumptions": [...], "dependencies": [...],
 "client_responsibilities": [...], "open_questions": [...], "risks": [...]}"""


def _req_summary(reqs: list[Requirement], feas: list[FeasibilityResult]) -> str:
    fmap = {f.requirement_id: f for f in feas}
    lines = []
    for r in reqs:
        f = fmap.get(r.id)
        cls = f.classification if f else "not_checked"
        lines.append(
            f"{r.id} [{r.status}/{r.priority}] {r.description} "
            f"(feasibility: {cls})"
        )
    return "\n".join(lines)


async def build_scope(
    extraction: Extraction,
    feasibility: list[FeasibilityResult],
) -> ScopeDocument:
    llm = get_llm()
    user = (
        "EXTRACTION:\n"
        f"Requirements:\n{_req_summary(extraction.requirements, feasibility)}\n"
        f"Decisions: {extraction.decisions}\n"
        f"Constraints: {extraction.constraints}\n"
        f"Open questions: {extraction.open_questions}\n"
        f"Commitments: {extraction.commitments}\n\n"
        "FEASIBILITY DETAIL:\n"
        + "\n".join(
            f"{f.requirement_id}: {f.classification} — {f.note}"
            for f in feasibility
        )
        + "\n\nBuild the scope JSON."
    )
    result = await llm.complete_json(system=SYSTEM, user=user, task="scope")
    data = result.data
    scope = ScopeDocument(
        objective=str(data.get("objective", "")) or "Deliver agreed requirements",
        problem=str(data.get("problem", "")) or "Client goals from meeting",
        requirements=extraction.requirements,
        solution=str(data.get("solution", "")),
        deliverables=[
            ScopeDeliverable(**d)
            for d in data.get("deliverables", [])
            if isinstance(d, dict) and d.get("name")
        ]
        or [ScopeDeliverable(name="Implementation", description="Confirmed requirements")],
        exclusions=_strlist(data.get("exclusions")),
        assumptions=_strlist(data.get("assumptions")),
        dependencies=_strlist(data.get("dependencies")),
        client_responsibilities=_strlist(data.get("client_responsibilities")),
        open_questions=_strlist(data.get("open_questions"))
        or extraction.open_questions,
        risks=_strlist(data.get("risks")),
    )
    return scope


def _strlist(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return []
