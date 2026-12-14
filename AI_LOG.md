# AI_LOG.md — working with the coding assistant

Tool: Claude (coding assistant), one continuous thread for the whole build.
Below are the five prompts that most moved the project forward, and one
answer I rejected.

## Five most useful prompts

**1. "Here is the sitemap and a sample article page. Inspect the real HTML
structure first — selector by selector — and only then write the parser.
Tell me what the content container, headings and in-body images look like."**
Why it mattered: parsing blind produces a parser that works on fixtures and
fails on the live site. The inspection found `.article-body`, the Freshdesk
S3 screenshot pattern with empty `alt`, and the three URL kinds
(articles/folders/categories) — the parser was written against observed DOM,
not assumptions.

**2. "Design the ingestion around a manifest: diff sitemap vs stored state,
process only new/changed, checkpoint every page, resume after crash, and
make reprocessing an unchanged article a no-op. Show me the state machine
before any crawler code."**
Why it mattered: this produced `pages` status transitions
(pending→fetched/failed/removed) and stable chunk ids — later the live crawl
*did* break mid-run twice, and resume + idempotency just worked.

**3. "The capstone says Tasks 2/3 must call Task 1 through its API and not
duplicate it. Write the typed contract first (shared-docs/API.md), then make
both clients refuse to function without it — including explicit degraded
states when the API is down."**
Why it mattered: contract-first meant the TypeScript client and Python client
were written against one document; when the KB went down during testing,
both degraded to holding/escalation states instead of hallucinating — exactly
the rubric's safety requirement.

**4. "Treat the 20-consecutive rule as a state machine with hard safety rails:
define 'unchanged' precisely, reset on any edit, block financial/reputation
categories forever, require admin enable, suspend after 3 post-enable edits.
Now write the tests that would catch a naive implementation."**
Why it mattered: the first implementation had exactly the bug the tests
later caught (state flipped to `counting` after edit #1 so the suspension
counter never reached 3). Test-first state machine design fixed it in one pass.

**5. "Before you claim anything works: build the eval runner, run it against
the real help center, and write EVALS.md from the CSV — including failures.
Compare hybrid vs bm25 vs vector on the same 22 questions."**
Why it mattered: the ablation immediately exposed the RRF-floor bug (bm25 and
vector returned zero hits) and produced the honest table now in EVALS.md.

## One answer I rejected

**The assistant's first draft of the change-differ proposed comparing the
follow-up meeting against the *latest generated draft scope*, arguing it
"keeps context current."** I rejected it: the brief explicitly requires
comparison against the **approved baseline** — otherwise an unapproved AI
suggestion from the previous run silently becomes an "agreed commitment" the
next time the client speaks, which is precisely how scope creep quietly
destroys margin. I had it rewritten (`scope_diff/differ.py`) to anchor on the
approved baseline version, keep unmentioned requirements as *unchanged* rather
than removed, and flag every addition as out-of-scope until quoted. The
"silence is not removal" test (SC-027) exists only because of that rejection.

## Honest note

This log reflects the real thread. Where the assistant produced code that
failed against live data (crawl ordering, RRF floor, autonomy counter,
IPv6 hang), the failure, fix and regression test are documented in EVALS.md
§ "Failures found during development" rather than edited out.
