# DESIGN.md — AI Tech Consultant

## 1. The problem, in our own words

A small software company sells websites and SaaS. Three things eat its margin:
staff hunting through help articles for answers, people writing the same
customer emails by hand, and senior staff turning vague client meetings
("make search better") into scopes and estimates a week later. Code is now the
cheap part; everything *around* code is not. We built one system that does
those three jobs, where two of the jobs lean on a single shared knowledge
service — so any software business could plug in its own help center later.

## 2. Architecture

```
                 ┌────────────────────────────────────────────┐
                 │  Task 1 · Knowledge Brain (Python)         │
                 │  sitemap → polite crawler → parser →       │
                 │  screenshots (Claude vision) → chunks →    │
                 │  hybrid index → RAG + citations → API      │
                 └───────────────▲──────────────▲─────────────┘
                    HTTP /query  │              │  HTTP /query
                 ┌──────────────┴───┐    ┌─────┴──────────────────┐
                 │ Task 2 · Inbox    │    │ Task 3 · Meeting→Scope │
                 │ (TypeScript)      │    │ (Python)               │
                 │ classify → KB →   │    │ analyst → feasibility  │
                 │ draft → review →  │    │ (via KB) → scope →     │
                 │ feedback → 20-rule│    │ estimate → proposal →  │
                 └───────────────────┘    │ diff vs baseline →     │
                                          │ human approval         │
                                          └────────────────────────┘
   shared: versioned prompts · structured JSON outputs · retries · usage/cost log
```

**Why one shared knowledge service.** The brief's critical rule: Tasks 2/3
must call Task 1's API, not copy it. We enforced it structurally — Task 2 has
a typed `KnowledgeClient`, Task 3 a typed `query_knowledge()`, and neither
contains product knowledge of its own. Fixing an article once fixes both.

## 3. Key design choices (and why)

| Choice | Why |
|---|---|
| **SQLite per task** | Zero ops, one file to inspect, WAL for concurrent read/write, and the corpus (1,560 articles / 10,938 chunks) fits easily. Storage sits behind small functions (`store.py`, `db.py`) so swapping to Postgres+pgvector touches one file. |
| **Hybrid retrieval (BM25 + dense, RRF fusion)** | Setting names ("Membership Pricing") are exact-token queries BM25 wins; paraphrases ("charge people for membership") need vectors. RRF fuses ranks without score calibration. Measured on 22 cases: hybrid keyword-support 0.944 vs vector-only 0.889; bm25-only 1.000 on this keyword-heavy set but weaker on paraphrase (see EVALS.md). |
| **Hashing embedder fallback** | The sandbox may lack network/model downloads. A deterministic char-n-gram embedder keeps everything runnable offline; `fastembed`/Voyage are auto-detected upgrades (`KB_EMBEDDER=auto`). |
| **Section-aware chunking** | Split at headings first so "configure payments" and "troubleshoot failed charges" stay separately retrievable; stable ids `sha1(url#idx)` make re-ingestion idempotent. |
| **Crawl = manifest + diff** | `pages` table stores lastmod/status/attempts; daily runs process only new/changed pages, deactivate removed ones, and resume mid-crawl after any crash. Rate: 0.6 s delay + 3 workers (≈1.6 req/s), 0 failures over 1,719 URLs. |
| **Screenshots as first-class evidence** | In-body Freshdesk S3 images are downloaded (capped 8/article), described by Claude vision with an `uncertain` flag, stored with heading context, and injected into retrieval as `[Screenshot …]` text — that's how KB-014/015 pass. |
| **Abstention over fluency** | The RAG prompt forces `insufficient_evidence` when evidence is missing; fabricated citations (`[S9]` we never returned) invalidate the answer; a missing KB → `status: error` + `needs_human`, never a guess. |
| **5 agents, not 15 (Task 3)** | Transcript Analyst → Product Feasibility (KB) → Scope → Estimation → Proposal/Review. Each has one job, a validated pydantic output, and a test. Extra agents would add handoff bugs, not value. |
| **Baseline-anchored diff (Task 3)** | Change reports compare the follow-up against the **approved baseline (v1)**, not the last draft — an unapproved AI suggestion can't silently become a commitment. Matching = Jaccard ≥ 0.45 for requirements, stem-containment ≥ 0.34 for removals; unmentioned ≠ removed. |
| **Autonomy with hard safety rails (Task 2)** | "Same kind" = one email category; "unchanged" = NFC+trim+whitespace-collapsed equality of draft vs sent text. 20 consecutive → *eligible*; auto-send additionally requires admin enable + low risk. refund/complaint/project/quote are **permanently blocked**; 3 post-enable edits or a quality incident → suspended. |
| **Versioned prompts (PROMPT_VERSION v1.2.0)** | Every draft stores prompt version + model, so prompt changes are A/B-testable against a frozen regression set and rollback is a config flip. |

## 4. Model choices

- **Claude at the centre** (brief requirement): drafting, classification,
  vision describing, feasibility judging, extraction, scoping, estimating.
  Routed: `claude-haiku-4-5`-class for classification (cheap, fast),
  `claude-sonnet-4-5`-class for drafting/extraction (quality).
- **Embeddings**: Voyage/fastembed when available, deterministic hashing as
  the always-works baseline (documented quality gap).
- Every call logs tokens/cost/latency to `usage_log`; EVALS.md reports them.
- **Honest status**: all numbers in EVALS.md were measured with the offline
  mock LLM + heuristic baselines because the API key was not yet available in
  this build environment; the same runners produce Claude numbers unchanged
  once `ANTHROPIC_API_KEY` is set. We report baseline numbers rather than
  invent Claude scores.

## 5. Features deliberately dropped

| Dropped | Why |
|---|---|
| Real email delivery (SMTP) | Simulated send via store state; documented in UI. Real provider = env config later, risk of accidental sends during demos. |
| Real vector DB (pgvector/Chroma) | SQLite+numpy serves 11k chunks in ~100 ms; ops cost unjustified at this scale. |
| Per-window re-embedding / reranker | Reranking helps but doubles latency/cost; deferred until evals show retrieval as the bottleneck. |
| Auto-send actually sending | Autonomy engine computes eligibility and gates; the send is recorded, not transmitted — safety until the rule is proven in production. |
| SMS/vendor notifications (Meeting B) | Explicitly scoped out of the sample project by the client in-transcript. |
| Multi-tenant auth | `KB_API_KEY`/`MTS_API_KEY` header check exists; full OAuth out of scope for 4 days. |

## 6. What breaks, and what we'd build next

**Known limitations (measured, see EVALS.md):**
1. **Abstention quality collapses to 0.25 with the mock LLM** — the extractive
   mock answers when any query term appears anywhere. The Claude prompt is
   built for this; needs a keyed re-run to confirm. This is the single most
   important number to re-measure with the key.
2. Heuristic-only classification in Task 2 scores 0.70 category / 0.50 risk —
   risk labels especially need Claude (they're context-dependent).
3. Hash embeddings are keyword-ish: paraphrase questions rely on BM25 terms.
4. Follow-up removals in mock mode can match a grab-bag baseline line
   (Meeting A's summary requirement absorbs the blog removal). Granular
   baseline requirements from Claude remove this.
5. Daily ingestion is a CLI/cron; no scheduler service built in.
6. `localhost` vs `127.0.0.1`: servers bind IPv4; clients default to
   `127.0.0.1` after we hit multi-second IPv6 resolution hangs (documented
   in API.md).

**Next (in order):** keyed Claude eval runs → pgvector if the corpus grows
10× → real email provider behind an approval queue → reranker → scheduled
daily crawl (systemd/cron) → feedback-driven prompt regression harness.

## 7. Failure behaviour (what a reviewer will see)

| Failure | System response |
|---|---|
| KB has no answer | `insufficient_evidence`, empty answer, `needs_human=true`, escalation ticket → expert answer becomes retrievable (`expert://…`) |
| KB unreachable (Task 2/3) | explicit `status:"error"`, draft degrades to holding message, no fabricated facts |
| LLM timeout | 3 retries with backoff, then visible error state in UI |
| Crawl interrupted | resume from manifest; unchanged pages are hash-skipped (idempotent) |
| Client changes scope (Meeting C) | change report vs approved baseline; new work flagged out-of-scope for re-quotation |
| Human hasn't approved | proposal/scope cannot be marked approved; API rejects wrong/duplicate versions |
