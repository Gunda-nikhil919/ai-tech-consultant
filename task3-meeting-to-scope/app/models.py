"""Structured outputs for Meeting to Scope (pydantic = schema validation)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Requirement(BaseModel):
    id: str = Field(pattern=r"^REQ-\d{3}$|^[A-Z]+-\d{3}$|^NEW-\d{3}$")
    description: str = Field(min_length=5, max_length=600)
    source: str = Field(default="", description="Meeting + passage reference")
    status: Literal["confirmed", "unclear", "disputed"] = "confirmed"
    priority: Literal["must-have", "should-have", "optional"] = "should-have"
    client_requested: bool = True
    acceptance_criteria: str = ""
    dependencies: list[str] = Field(default_factory=list)
    estimate_status: Literal["not_estimated", "estimated", "needs_review"] = "not_estimated"


class Extraction(BaseModel):
    """Output of the Transcript Analyst."""
    requirements: list[Requirement] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    removals: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    commitments: list[str] = Field(default_factory=list)


FeasibilityClass = Literal[
    "existing_configuration",
    "existing_feature_limited",
    "custom_development",
    "needs_clarification",
]


class FeasibilityResult(BaseModel):
    requirement_id: str
    classification: FeasibilityClass
    evidence: str = ""
    source_url: str = ""
    note: str = ""
    needs_human: bool = False


class ScopeDeliverable(BaseModel):
    name: str
    description: str
    acceptance_criteria: str = ""


class ScopeDocument(BaseModel):
    objective: str
    problem: str
    requirements: list[Requirement]
    solution: str
    deliverables: list[ScopeDeliverable]
    exclusions: list[str]
    assumptions: list[str]
    dependencies: list[str]
    client_responsibilities: list[str]
    open_questions: list[str]
    risks: list[str]


class EstimateTask(BaseModel):
    task: str
    requirement_ids: list[str] = Field(default_factory=list)
    low_h: float = Field(ge=0)
    likely_h: float = Field(ge=0)
    high_h: float = Field(ge=0)
    assumptions: str = ""
    confidence: Literal["low", "medium", "high"] = "medium"


class Estimate(BaseModel):
    tasks: list[EstimateTask]
    total_low_h: float = 0
    total_likely_h: float = 0
    total_high_h: float = 0
    contingency_pct: float = 15.0
    method: str = "task decomposition with low/likely/high ranges"


class Proposal(BaseModel):
    title: str
    executive_summary: str
    scope_summary: str
    timeline_weeks: int = 4
    estimate: Estimate
    pricing: dict[str, float | str] = Field(default_factory=dict)
    client_responsibilities: list[str]
    exclusions: list[str]
    risks: list[str]
    next_steps: str


class ChangeItem(BaseModel):
    kind: Literal["added", "modified", "removed", "unchanged", "out_of_scope"]
    requirement_id: str
    description: str
    detail: str = ""
    estimate_impact_h: float = 0.0


class ChangeReport(BaseModel):
    project_id: str
    baseline_version: int
    items: list[ChangeItem]
    summary: str = ""


class Approval(BaseModel):
    version: int
    approved_by: str
    approved_at: str
    artifact: Literal["scope", "proposal", "change_report"]


# --- API request/response --------------------------------------------------
class TranscriptIn(BaseModel):
    project_id: str | None = None
    label: str = Field(min_length=1, max_length=120)
    meeting_date: str = ""
    text: str = Field(min_length=50)


class ProjectOut(BaseModel):
    id: str
    name: str
    created_at: str
    baseline_version: int | None
    approval: Approval | None = None
    status: str = "extracting"


class PipelineResult(BaseModel):
    project_id: str
    meeting_id: str
    extraction: Extraction
    feasibility: list[FeasibilityResult]
    scope: ScopeDocument
    estimate: Estimate
    proposal: Proposal
    change_report: ChangeReport | None = None
    usage: dict = Field(default_factory=dict)
