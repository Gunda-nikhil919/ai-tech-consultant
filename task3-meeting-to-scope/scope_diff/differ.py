"""Scope comparison: new meeting extraction vs APPROVED baseline.

Critical rule (guide Step 3.10): compare against the approved baseline, not
the last generated draft — an unapproved AI suggestion must never become an
"agreed commitment" by accident.

Matching strategy (documented):
  * token-overlap similarity (Jaccard >= 0.45) pairs new requirements with
    baseline ids -> "modified" when description/priority/status changed,
    else "unchanged"
  * unmatched new requirements -> "added"; in a follow-up meeting they are
    also flagged "out_of_scope" when no approval covers them yet
  * analyst-extracted removals matched to baseline -> "removed"
  * baseline items never mentioned stay "unchanged" (silence != removal)
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.models import ChangeItem, ChangeReport, Extraction, Requirement

_STOP = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with",
    "we", "our", "us", "by", "as", "at", "is", "be", "that", "this", "it",
    "can", "should", "must", "need", "want", "please", "when", "from", "all",
    "new", "add", "added", "make", "more", "able", "into", "their", "has",
    # discourse markers — they create false matches between short phrases
    "actually", "right", "yes", "just", "well", "okay", "now", "so", "no",
    "also", "really", "sure", "fine", "there", "here", "then", "very",
}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOP}


def _stems(text: str) -> set[str]:
    """Prefix-4 stems: sponsor/sponsored, filter/filtering all align."""
    return {t[:4] for t in _tokens(text) if len(t) >= 4}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def containment(a: str, b: str) -> float:
    """|intersection| / min(|a|,|b|) on stems — better for short phrases
    like removal statements matching longer baseline descriptions."""
    ta, tb = _stems(a), _stems(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


@dataclass
class DiffConfig:
    match_threshold: float = 0.45


def compare(
    baseline: list[Requirement],
    extraction: Extraction,
    *,
    baseline_version: int,
    project_id: str,
    cfg: DiffConfig | None = None,
) -> ChangeReport:
    cfg = cfg or DiffConfig()
    items: list[ChangeItem] = []
    matched_new: set[str] = set()
    matched_base: set[str] = set()

    # 1) pair new requirements with baseline ids
    for new_req in extraction.requirements:
        best_id, best_sim = "", 0.0
        for base in baseline:
            if base.id in matched_base:
                continue
            s = similarity(base.description, new_req.description)
            if s > best_sim:
                best_id, best_sim = base.id, s
        if best_id and best_sim >= cfg.match_threshold:
            base = next(b for b in baseline if b.id == best_id)
            matched_base.add(best_id)
            matched_new.add(new_req.id)
            changes = []
            if base.priority != new_req.priority:
                changes.append(f"priority {base.priority} -> {new_req.priority}")
            if base.status != new_req.status:
                changes.append(f"status {base.status} -> {new_req.status}")
            if similarity(base.description, new_req.description) < 0.92:
                changes.append(
                    f"description refined: '{base.description}' -> "
                    f"'{new_req.description}'"
                )
            if changes:
                items.append(
                    ChangeItem(
                        kind="modified",
                        requirement_id=best_id,
                        description=new_req.description,
                        detail="; ".join(changes),
                    )
                )
            else:
                items.append(
                    ChangeItem(
                        kind="unchanged",
                        requirement_id=best_id,
                        description=base.description,
                    )
                )

    # 2) explicit removals from the follow-up (containment: short "drop X"
    #    phrases must still match long baseline descriptions)
    for removal_text in extraction.removals:
        best_id, best_sim = "", 0.0
        for base in baseline:
            if base.id in matched_base:
                continue
            s = containment(base.description, removal_text)
            if s > best_sim:
                best_id, best_sim = base.id, s
        if best_id and best_sim >= 0.34:
            matched_base.add(best_id)
            items.append(
                ChangeItem(
                    kind="removed",
                    requirement_id=best_id,
                    description=next(
                        b.description for b in baseline if b.id == best_id
                    ),
                    detail=f"dropped per follow-up: '{removal_text[:120]}'",
                )
            )
        else:
            items.append(
                ChangeItem(
                    kind="removed",
                    requirement_id="UNMATCHED",
                    description=removal_text,
                    detail="removal not matched to a baseline requirement",
                )
            )

    # 3) genuinely new requirements -> added + out-of-scope flag
    for new_req in extraction.requirements:
        if new_req.id in matched_new:
            continue
        items.append(
            ChangeItem(
                kind="added",
                requirement_id=new_req.id,
                description=new_req.description,
                detail="not in approved baseline",
            )
        )
        items.append(
            ChangeItem(
                kind="out_of_scope",
                requirement_id=new_req.id,
                description=new_req.description,
                detail="requires clarification and separate quotation",
            )
        )

    # 4) baseline items never mentioned -> unchanged (silence != removal)
    for base in baseline:
        if base.id not in matched_base:
            items.append(
                ChangeItem(
                    kind="unchanged",
                    requirement_id=base.id,
                    description=base.description,
                    detail="not discussed in this meeting",
                )
            )

    added = sum(1 for i in items if i.kind == "added")
    modified = sum(1 for i in items if i.kind == "modified")
    removed = sum(1 for i in items if i.kind == "removed")
    oos = sum(1 for i in items if i.kind == "out_of_scope")
    summary = (
        f"vs baseline v{baseline_version}: +{added} added, "
        f"~{modified} modified, -{removed} removed, {oos} out-of-scope flag(s)"
    )
    return ChangeReport(
        project_id=project_id,
        baseline_version=baseline_version,
        items=items,
        summary=summary,
    )
