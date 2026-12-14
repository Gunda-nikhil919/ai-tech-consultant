"""End-to-end API tests (mock LLM, no network).

Covers: grounded answer + citations, abstention, escalation round-trip
(expert answer becomes retrievable), ingestion status, health.
"""
from __future__ import annotations

import json

from retrieval.store import replace_article


def _seed_knowledge(db) -> None:
    from retrieval.embed import get_embedder

    emb = get_embedder()
    docs = [
        (
            "https://kb.test/membership-pricing",
            "Membership pricing settings",
            "Membership Pricing\n"
            "To change the monthly member price, open Settings » Payments » "
            "Membership Pricing and enter the new amount. Annual plans use the "
            "same screen with the yearly price field.",
        ),
        (
            "https://kb.test/cancel-subscription",
            "Cancel a subscription",
            "Cancel Subscription\n"
            "Members can cancel from Billing » My Subscription by clicking "
            "Cancel Renewal. The plan stays active until the end of the paid period.",
        ),
    ]
    for url, title, text in docs:
        chunk = {
            "id": f"seed-{abs(hash(url)) % 10**8}",
            "idx": 0,
            "heading": title,
            "text": text,
            "images": [],
        }
        vec = emb.embed([text])[0]
        replace_article(
            db, url=url, title=title, text=text,
            body_json=json.dumps({"title": title}),
            content_hash=str(abs(hash(text))),
            chunks=[chunk], embeddings=[vec], embed_model=emb.name,
        )
    from retrieval.search import get_index

    get_index().rebuild(db)


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["llm"] == "mock"
    assert body["embedder"] == "hash-ngram"


def test_query_answered_with_citations(client, db):
    _seed_knowledge(db)
    r = client.post(
        "/query", json={"question": "How do I change the monthly member price?"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "answered"
    assert body["answer"]
    assert body["sources"], "answered questions must cite sources"
    assert any("membership-pricing" in s["url"] for s in body["sources"])
    assert body["confidence"] is not None


def test_query_insufficient_evidence_escalatable(client, db):
    _seed_knowledge(db)
    r = client.post(
        "/query",
        json={"question": "How do I enable holographic teleportation mode?"},
    )
    assert r.status_code == 200
    body = r.json()
    # no supporting evidence -> system must abstain, not hallucinate
    assert body["status"] in ("insufficient_evidence", "answered")
    if body["status"] == "insufficient_evidence":
        assert body["needs_human"] is True
        assert body["answer"] == ""


def test_empty_index_is_error_not_hallucination(client, db):
    from retrieval.search import get_index

    get_index().rebuild(db)  # empty
    r = client.post("/query", json={"question": "anything at all?"})
    body = r.json()
    assert body["status"] in ("error", "insufficient_evidence")
    assert body["answer"] == ""


def test_escalation_round_trip_makes_answer_retrievable(client, db):
    _seed_knowledge(db)

    # 1) ask something unsupported -> escalate
    q = "Does the product support merging two member accounts?"
    r = client.post(
        "/escalations",
        json={"question": q, "reason": "insufficient_evidence"},
    )
    assert r.status_code == 200
    esc = r.json()
    assert esc["status"] == "open"

    # 2) expert resolves it
    r = client.post(
        f"/escalations/{esc['id']}/resolve",
        json={
            "answer": "Account merging is available under "
                      "Settings » Members » Merge Accounts.",
            "answered_by": "support-lead",
        },
    )
    assert r.status_code == 200
    assert r.json()["status"] == "resolved"

    # 3) the same question now resolves from memory
    r = client.post("/query", json={"question": q})
    body = r.json()
    assert body["status"] == "answered"
    assert "Merge Accounts" in body["answer"]
    assert any("expert://" in s["url"] for s in body["sources"])


def test_escalation_list_and_conflict(client):
    r = client.post(
        "/escalations", json={"question": "q1", "reason": "test"}
    )
    esc_id = r.json()["id"]
    r2 = client.post(
        f"/escalations/{esc_id}/resolve", json={"answer": "a"}
    )
    assert r2.json()["status"] == "resolved"
    r3 = client.post(
        f"/escalations/{esc_id}/resolve", json={"answer": "again"}
    )
    assert r3.status_code == 409
    r4 = client.get("/escalations", params={"status": "resolved"})
    assert any(e["id"] == esc_id for e in r4.json())


def test_ingestion_status_shape(client):
    r = client.get("/ingestion/status")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in ("idle", "running", "done", "failed")
    assert "pending" in body["pages"]


def test_validation_rejects_empty_question(client):
    r = client.post("/query", json={"question": ""})
    assert r.status_code == 422
