"""CLI: run ingestion from the command line.

Usage:
  python -m ingestion.cli daily            # sitemap diff, changed only
  python -m ingestion.cli full             # process everything pending
  python -m ingestion.cli daily --budget 20
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from ingestion.crawler import run_ingestion


async def _main() -> int:
    parser = argparse.ArgumentParser(prog="ingestion.cli")
    parser.add_argument("mode", choices=["daily", "full"], nargs="?", default="daily")
    parser.add_argument("--budget", type=int, default=0)
    args = parser.parse_args()

    async def on_progress(msg: str, data: dict) -> None:
        interesting = {"sitemap_diffed", "queue_ready", "run_finished",
                       "run_failed", "page_failed"}
        if msg in interesting:
            print(f"[{msg}] {data}", flush=True)

    report = await run_ingestion(
        mode=args.mode, budget=args.budget, on_progress=on_progress
    )
    print("\n=== ingestion report ===")
    for k, v in report.to_dict().items():
        print(f"  {k}: {v}")
    return 0 if report.pages_failed == 0 or report.pages_parsed > 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
