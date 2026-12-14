"""Proposal Agent: client-ready document assembled from scope + estimate.

Pricing is derived from explicit, configurable assumptions (hourly rate,
currency, contingency) — never an invented fixed price. The proposal stays
consistent with feasibility: it must not promise what the feasibility agent
marked unverified.
"""
from __future__ import annotations

from app import config
from app.models import Estimate, FeasibilityResult, Proposal, ScopeDocument
from agents.llm import get_llm

SYSTEM = """You are a consultancy proposal writer. Combine the scope and
estimate into a client-ready proposal.

Rules:
- Stay strictly consistent with the provided scope and estimate; do not add
  work, integrations, or dates that are not in the inputs.
- If pricing shows only hours + rate, describe pricing as hourly with the
  stated assumptions; do not invent a fixed fee.
- Be concrete and short. Plain English for a busy founder.
- Mention open questions honestly instead of hiding them.

Return ONLY JSON:
{"title","executive_summary","scope_summary","timeline_weeks",
 "client_responsibilities":[...],"exclusions":[...],"risks":[...],
 "next_steps"}"""


async def compose(
    scope: ScopeDocument,
    estimate: Estimate,
    feasibility: list[FeasibilityResult],
    *,
    hourly_rate: float | None = None,
    currency: str | None = None,
) -> Proposal:
    llm = get_llm()
    rate = hourly_rate if hourly_rate is not None else config.DEFAULT_HOURLY_RATE
    cur = currency or config.DEFAULT_CURRENCY
    fmap = {f.requirement_id: f for f in feasibility}

    unverified = [
        r.id
        for r in scope.requirements
        if r.id in fmap and fmap[r.id].classification == "needs_clarification"
    ]
    user = (
        f"SCOPE:\nObjective: {scope.objective}\nProblem: {scope.problem}\n"
        f"Solution: {scope.solution}\n"
        "Deliverables:\n"
        + "\n".join(f"- {d.name}: {d.description}" for d in scope.deliverables)
        + f"\nExclusions: {scope.exclusions}\nOpen questions: {scope.open_questions}\n"
        + f"\nESTIMATE: low {estimate.total_low_h}h / likely "
        f"{estimate.total_likely_h}h / high {estimate.total_high_h}h "
        f"(+{estimate.contingency_pct}% contingency)\n"
        f"Tasks:\n"
        + "\n".join(
            f"- {t.task}: {t.low_h}-{t.likely_h}-{t.high_h}h"
            for t in estimate.tasks
        )
        + f"\n\nPRICING ASSUMPTIONS: rate {rate} {cur}/hour, contingency "
        f"{estimate.contingency_pct}%\n"
        + (f"UNVERIFIED REQUIREMENTS (do not promise delivery): {unverified}\n"
           if unverified else "")
        + "\nCompose the proposal JSON."
    )
    result = await llm.complete_json(system=SYSTEM, user=user, task="proposal")
    data = result.data

    likely_total = estimate.total_likely_h * (1 + estimate.contingency_pct / 100)
    pricing: dict[str, float | str] = {
        "model": "hourly",
        "currency": cur,
        "hourly_rate": rate,
        "estimate_low_h": estimate.total_low_h,
        "estimate_likely_h": estimate.total_likely_h,
        "estimate_high_h": estimate.total_high_h,
        "indicative_low": round(estimate.total_low_h * rate, 2),
        "indicative_likely": round(likely_total * rate, 2),
        "indicative_high": round(
            estimate.total_high_h * rate * (1 + estimate.contingency_pct / 100), 2
        ),
        "note": "Indicative only — hours x rate; not a fixed quote until approved.",
    }

    return Proposal(
        title=str(data.get("title", "Project Proposal")),
        executive_summary=str(data.get("executive_summary", "")),
        scope_summary=str(data.get("scope_summary", scope.solution)),
        timeline_weeks=int(data.get("timeline_weeks", 4) or 4),
        estimate=estimate,
        pricing=pricing,
        client_responsibilities=scope.client_responsibilities,
        exclusions=scope.exclusions,
        risks=scope.risks,
        next_steps=str(data.get("next_steps", "Review and approve the scope.")),
    )
