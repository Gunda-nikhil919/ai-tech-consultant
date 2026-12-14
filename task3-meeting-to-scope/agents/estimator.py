"""Estimation Agent: task decomposition with low/likely/high hour ranges.

Rules:
  * derive tasks from the actual scope, not generic boilerplate
  * every task records assumptions + confidence
  * configuration tasks (existing features) are far cheaper than custom dev
  * totals expose uncertainty — no single "precise" number without ranges
"""
from __future__ import annotations

from app.models import Estimate, EstimateTask, FeasibilityResult, ScopeDocument
from agents.llm import get_llm

SYSTEM = """You are a senior developer estimating work for a small agency.

Decompose the scope into engineering tasks. For each: low/likely/high hours,
which requirement ids it covers, assumptions, confidence (low/medium/high).

Rules:
- Requirements classified existing_configuration need only light config/QA
  hours (typically 0.5-2h), NOT full feature builds.
- existing_feature_limited: partial work + workaround.
- custom_development: full build hours.
- needs_clarification: small spike/investigation hours only, confidence low.
- Include requirements clarification, testing, deployment as separate tasks.
- Ranges must widen with uncertainty; high >= likely >= low always.

Return ONLY JSON:
{"tasks":[{"task","requirement_ids","low_h","likely_h","high_h",
           "assumptions","confidence"}]}"""


async def estimate(
    scope: ScopeDocument, feasibility: list[FeasibilityResult]
) -> Estimate:
    llm = get_llm()
    fmap = {f.requirement_id: f for f in feasibility}
    req_lines = "\n".join(
        f"{r.id}: {r.description} "
        f"[{fmap[r.id].classification if r.id in fmap else 'unknown'}]"
        for r in scope.requirements
    )
    user = (
        f"SCOPE OBJECTIVE: {scope.objective}\n"
        f"DELIVERABLES:\n"
        + "\n".join(f"- {d.name}: {d.description}" for d in scope.deliverables)
        + f"\n\nREQUIREMENTS WITH FEASIBILITY:\n{req_lines}\n\n"
        "Estimate as JSON."
    )
    result = await llm.complete_json(system=SYSTEM, user=user, task="estimate")
    tasks: list[EstimateTask] = []
    for t in result.data.get("tasks", []) if isinstance(result.data, dict) else []:
        if not isinstance(t, dict) or not t.get("task"):
            continue
        try:
            low = float(t.get("low_h", 0))
            likely = float(t.get("likely_h", low))
            high = float(t.get("high_h", likely))
            if high < likely:
                high = likely
            if likely < low:
                likely = low
            tasks.append(
                EstimateTask(
                    task=str(t["task"])[:200],
                    requirement_ids=[str(x) for x in t.get("requirement_ids", [])][:20],
                    low_h=low,
                    likely_h=likely,
                    high_h=high,
                    assumptions=str(t.get("assumptions", ""))[:400],
                    confidence=t.get("confidence", "medium")
                    if t.get("confidence") in ("low", "medium", "high")
                    else "medium",
                )
            )
        except Exception:
            continue
    if not tasks:
        tasks = [
            EstimateTask(task="Requirements & design", low_h=2, likely_h=3, high_h=5),
            EstimateTask(task="Implementation", low_h=6, likely_h=10, high_h=16),
            EstimateTask(task="Testing & deployment", low_h=2, likely_h=4, high_h=7),
        ]
    est = Estimate(tasks=tasks)
    est.total_low_h = round(sum(t.low_h for t in tasks), 1)
    est.total_likely_h = round(sum(t.likely_h for t in tasks), 1)
    est.total_high_h = round(sum(t.high_h for t in tasks), 1)
    return est
