# AI Tech Consultant

One system, three connected services: a **Knowledge Brain** built from the
Brilliant Directories help center (1,560 articles, screenshot-aware, refreshed
daily), an **Inbox Agent** that drafts grounded customer-email replies, and a
**Meeting-to-Scope** pipeline that turns client transcripts into a scope, hour
estimate, proposal — and a change report when the client changes their mind.
Tasks 2 and 3 consume Task 1 **only through its API**.

## Prerequisites

- Python 3.11+ , Node 20+
- `ANTHROPIC_API_KEY` (optional — everything runs offline in mock mode without it)
- One-time: `pip install -r task1-knowledge-brain/requirements.txt -r task3-meeting-to-scope/requirements.txt`
  and `cd task2-inbox-agent && npm install`

## Run everything with one command

```bash
./run.sh            # start all three   (./run.sh status | ./run.sh stop)
```

| Service | URL | Language |
|---------|-----|----------|
| Knowledge Brain API (docs `/docs`) | http://127.0.0.1:8000 | Python |
| Inbox Agent review UI | http://127.0.0.1:3000 | TypeScript |
| Meeting → Scope UI | http://127.0.0.1:8010 | Python |

First run only — seed the knowledge base (≈18 min, polite crawl, resumable):

```bash
cd task1-knowledge-brain && python3 -m ingestion.cli full
```

To leave mock mode and use Claude: `export ANTHROPIC_API_KEY=...` before `./run.sh`.

## Tests & evals (all reproducible)

```bash
cd task1-knowledge-brain && python3 -m pytest -q          # 29 tests
cd task3-meeting-to-scope && python3 -m pytest -q         # 14 tests
cd task2-inbox-agent && npm test && npm run typecheck     # 18 tests, strict TS

python3 evaluation/run_evals.py --strategy hybrid         # 22 KB cases (also bm25|vector)
cd task2-inbox-agent && npm run eval                       # 50 email cases
cd task3-meeting-to-scope && python3 evaluation/run_evals.py   # 32 checks
```

Results land in `evaluation/results/` (CSV + JSON). Measured numbers are in
[EVALS.md](EVALS.md); design rationale in [DESIGN.md](DESIGN.md); the AI
assistant log in [AI_LOG.md](AI_LOG.md).

## Layout

```
task1-knowledge-brain/   Python  — crawl, parse, screenshots, RAG, API
task2-inbox-agent/       TypeScript — classify → knowledge → draft → review → learn
task3-meeting-to-scope/  Python — agents → scope → estimate → proposal → diff
shared-docs/API.md       The contract Tasks 2/3 are written against
run.sh                   One-command start/stop/status
```
