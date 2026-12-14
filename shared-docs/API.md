# Knowledge Brain API — client contract

Tasks 2 and 3 (and any other client) use ONLY this contract. Base URL:
`http://127.0.0.1:8000` (use `127.0.0.1`, not `localhost` — IPv6 resolution
can hang when the service binds IPv4).

Auth: optional. If the server is started with `KB_API_KEY=...`, send
`X-API-Key: <value>` on every request except `/health`.

## POST /query

Ask a question. Returns a grounded answer with citations, or an explicit
"I don't know" — never a fabricated answer.

```jsonc
// request
{
  "question": "How do I change the membership price?",
  "top_k": 6,              // optional, 1..20, default 6
  "include_images": true,  // optional, attach screenshot references
  "strategy": "hybrid"     // optional: hybrid | bm25 | vector (evals only)
}

// response 200
{
  "request_id": "26ec2ad92ca2",
  "question": "...",
  "answer": "Grounded answer with [S1] citation markers",
  "status": "answered",            // answered | insufficient_evidence | error
  "sources": [
    {"title": "...", "url": "https://...", "relevance": 0.028, "heading": "..."}
  ],
  "images": [
    {"image_url": "https://...", "description": "Screenshot shows...", "heading": "..."}
  ],
  "confidence": 0.75,              // 0..1, calibrated-ish; treat as advisory
  "needs_human": false,            // true => escalate
  "model": "claude-sonnet-4-5",    // or "mock"
  "latency_ms": 142.0,
  "error": null
}
```

**Client rules**
- `status=error` → service problem; retry with backoff, then fail visibly.
  Do NOT draft content from an error response.
- `status=insufficient_evidence` → knowledge base has no answer; create an
  escalation. Do NOT answer from your own model knowledge.
- `needs_human=true` → same as insufficient (plus any internal reason).

## POST /ingestion/run

```jsonc
// request  { "mode": "daily" | "full", "budget": 0 }   // budget: max pages, 0 = all
// response 200 | 409 if a run is already in progress
{ "run_id": null, "mode": "daily", "status": "running",
  "pages": {"pending": 0, "fetched": 1717, "failed": 0, "removed": 0} }
```

## GET /ingestion/status

```jsonc
{ "run_id": 3, "mode": "daily", "status": "done",
  "pages": {"pending": 43, "fetched": 1674, "failed": 0, "removed": 0},
  "report": {"articles_new": 12, "articles_updated": 0, "pages_removed": 0, "...": "..."},
  "started_at": "...", "finished_at": "..." }
```

## Escalations (human-in-the-loop)

```jsonc
POST /escalations
// req  { "question": "...", "evidence": [Source...], "reason": "insufficient_evidence" }
// res  { "id": 7, "question": "...", "status": "open", "created_at": "...", ... }

GET  /escalations?status=open          -> [Escalation...]
POST /escalations/{id}/resolve
// req  { "answer": "expert-approved answer", "answered_by": "priya" }
// res  Escalation with status="resolved"
```
Resolved answers are stored as **versioned knowledge records** and become
retrievable on the next `/query` (their source URL is `expert://escalation/{id}`).

## GET /health

```jsonc
{ "status": "ok" | "degraded", "llm": "claude:...", "embedder": "hash-ngram",
  "chunks": 10938, "articles": 1560, "version": "0.1.0" }
```
`degraded` means the index is empty (ingestion not run yet).

## GET /stats

Storage counts + per-task/model usage (calls, tokens, cost, avg latency)
from the `usage_log` table — used by EVALS.md cost reporting.

## Error codes

| Code | Meaning |
|------|---------|
| 401  | missing/invalid `X-API-Key` (only when `KB_API_KEY` set) |
| 422  | validation failed (empty question, bad types) |
| 409  | ingestion already running |
| 500  | internal error — retry with backoff |
