"""Transcript parsing, windowing and staged extraction."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

os.environ.setdefault("MTS_MOCK_LLM", "1")

from app.models import Extraction, Requirement
from agents.transcript_analyst import (
    chunk_turns,
    extract_from_transcript,
    merge_extractions,
    parse_turns,
)

TRANSCRIPTS = Path(__file__).resolve().parent.parent / "transcripts"


def _load(name: str) -> str:
    return (TRANSCRIPTS / name).read_text(encoding="utf-8")


def test_parse_turns_real_meeting():
    turns = parse_turns(_load("meeting_a_website_improvements.md"))
    assert len(turns) >= 45
    speakers = {t["speaker"] for t in turns}
    assert "Alex" in speakers and "Maya" in speakers
    assert all(t["text"] for t in turns)


def test_chunk_turns_covers_all():
    turns = parse_turns(_load("meeting_a_website_improvements.md"))
    chunks = chunk_turns(turns, size=20)
    assert sum(len(c) for c in chunks) == len(turns)
    assert len(chunks) >= 3


def test_merge_renumbers_and_dedupes():
    a = Extraction(requirements=[
        Requirement(id="REQ-001", description="Add category filter to search"),
        Requirement(id="REQ-002", description="Fix mobile map tap behavior"),
    ])
    b = Extraction(
        requirements=[
            Requirement(id="REQ-001", description="Add category filter to search"),  # dup
            Requirement(id="REQ-001", description="Add weekend events filter"),      # new
        ],
        decisions=["deadline confirmed"],
    )
    merged = merge_extractions([a, b])
    ids = [r.id for r in merged.requirements]
    assert ids == ["REQ-001", "REQ-002", "REQ-003"], ids
    assert len(merged.decisions) == 1


def test_staged_extraction_long_transcript():
    """Meeting A (>40 turns) must be processed in multiple windows."""
    extraction, usage = asyncio.run(
        extract_from_transcript(_load("meeting_a_website_improvements.md"))
    )
    assert usage["windows"] >= 2, "long transcript must stage"
    assert extraction.requirements
    ids = [r.id for r in extraction.requirements]
    assert len(ids) == len(set(ids)), "ids must be unique after merge"
    # every requirement keeps a source reference for verifiability
    assert all(r.source for r in extraction.requirements)
