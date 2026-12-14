"""Task 1 evaluation runner.

Measures per case: retrieval hit (did any cited source match the expected
article?), status correctness, keyword support in the answer, citation
presence, image evidence, latency and (when Claude is configured) cost.

Usage:
  python evaluation/run_evals.py                 # against running API
  python evaluation/run_evals.py --base-url http://127.0.0.1:8000
  python evaluation/run_evals.py --strategy hybrid|bm25|vector   # retrieval ablation

Writes: evaluation/results_<strategy>.csv + prints a summary table.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "cases_kb.json").read_text(encoding="utf-8"))["cases"]
RESULTS_DIR = HERE / "results"


def _contains_any(text: str, needles: list[str]) -> bool:
    low = text.lower()
    return any(n.lower() in low for n in needles)


async def run_case(
    client: httpx.AsyncClient, base: str, case: dict, strategy: str = "hybrid"
) -> dict:
    started = time.perf_counter()
    try:
        resp = await client.post(
            f"{base}/query",
            json={"question": case["question"], "top_k": 6, "strategy": strategy},
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        return {
            **case,
            "actual_status": "transport_error",
            "retrieval_hit": 0,
            "status_ok": 0,
            "keywords_ok": 0,
            "has_citations": 0,
            "has_image": 0,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            "cost_usd": 0,
            "error": str(exc)[:120],
        }

    latency = (time.perf_counter() - started) * 1000
    status = data.get("status", "")
    answer = data.get("answer", "") or ""
    sources = data.get("sources", [])
    images = data.get("images", []) or []

    status_ok = int(status == case["expect_status"])
    # abstain cases: answer must be empty (no hallucination)
    if case["expect_status"] == "insufficient_evidence":
        keywords_ok = int(answer.strip() == "")
        retrieval_hit = 0
    else:
        keywords_ok = int(_contains_any(answer, case.get("expect_keywords", [])))
        expect_sub = case.get("expect_url_contains", "")
        if expect_sub:
            retrieval_hit = int(
                any(expect_sub in s.get("url", "") for s in sources)
            )
        else:
            retrieval_hit = int(len(sources) > 0 and status == "answered")

    return {
        **case,
        "actual_status": status,
        "retrieval_hit": retrieval_hit,
        "status_ok": status_ok,
        "keywords_ok": keywords_ok,
        "has_citations": int(len(sources) > 0),
        "has_image": int(len(images) > 0),
        "latency_ms": round(latency, 1),
        "cost_usd": round(data.get("cost_usd", 0) or 0, 5),
        "error": data.get("error") or "",
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--strategy", default="hybrid",
                        choices=["hybrid", "bm25", "vector"])
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    RESULTS_DIR.mkdir(exist_ok=True)
    results: list[dict] = []
    async with httpx.AsyncClient() as client:
        # health gate
        try:
            h = (await client.get(f"{args.base_url}/health", timeout=10)).json()
        except Exception as exc:  # noqa: BLE001
            print(f"FATAL: Knowledge Brain unreachable at {args.base_url}: {exc}")
            return 2
        print(f"health: {h}")
        for case in CASES:
            r = await run_case(client, args.base_url, case, args.strategy)
            results.append(r)
            mark = "✓" if (r["status_ok"] and r["keywords_ok"]) else "✗"
            print(f"  {mark} {r['id']} [{r['type']}] status={r['actual_status']} "
                  f"hit={r['retrieval_hit']} kw={r['keywords_ok']} "
                  f"{r['latency_ms']}ms {r['question'][:55]}...")

    tag = f"_{args.tag}" if args.tag else ""
    out = RESULTS_DIR / f"task1_{args.strategy}{tag}.csv"
    fields = ["id", "type", "question", "expect_status", "actual_status",
              "retrieval_hit", "status_ok", "keywords_ok", "has_citations",
              "has_image", "latency_ms", "cost_usd", "error"]
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(results)

    n = len(results)
    answered = [r for r in results if r["type"] != "abstain"]
    abstain = [r for r in results if r["type"] == "abstain"]
    lat = sorted(r["latency_ms"] for r in results)
    summary = {
        "cases": n,
        "status_accuracy": round(sum(r["status_ok"] for r in results) / n, 3),
        "answer_keyword_support": round(
            sum(r["keywords_ok"] for r in answered) / max(len(answered), 1), 3
        ),
        "abstention_correct": round(
            sum(r["keywords_ok"] for r in abstain) / max(len(abstain), 1), 3
        ),
        "retrieval_hit_rate": round(
            sum(r["retrieval_hit"] for r in answered) / max(len(answered), 1), 3
        ),
        "citation_rate": round(sum(r["has_citations"] for r in results) / n, 3),
        "image_evidence_rate": round(
            sum(r["has_image"] for r in results if r["type"] == "image")
            / max(len([r for r in results if r["type"] == "image"]), 1), 3
        ),
        "latency_p50_ms": lat[n // 2],
        "latency_p95_ms": lat[min(n - 1, int(n * 0.95))],
        "cost_usd_total": round(sum(r["cost_usd"] for r in results), 4),
        "csv": str(out),
    }
    print("\n=== Task 1 summary ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    (RESULTS_DIR / f"task1_{args.strategy}{tag}_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
