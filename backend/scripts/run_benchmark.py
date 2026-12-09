#!/usr/bin/env python
"""Run calibrated pinned benchmark tasks with the production lifespan and queue."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.api.benchmarks import submit_campaign
from app.benchmarks.bugsinpy import BugsInPyAdapter
from app.db.connection import init_db
from app.db.repository import campaign_detail
from app.domain.schemas import CampaignCreate, Variant
from app.main import app, lifespan


async def run(args: argparse.Namespace) -> int:
    adapter = BugsInPyAdapter(Path(args.manifest).resolve())
    init_db()
    if args.calibrate:
        report = await asyncio.to_thread(
            adapter.calibrate, args.calibrate, progress=lambda message: print(message, flush=True)
        )
        print(json.dumps(report, indent=2))
        return 0 if report["status"] == "passed" else 1
    tasks = [task.task_id for task in adapter.list_tasks() if task.ready]
    if not tasks:
        print("No calibrated tasks available. Supply pinned task metadata and calibrate it first.")
        return 1
    async with lifespan(app):
        campaign = submit_campaign(
            CampaignCreate(task_ids=tasks, variants=[Variant(v) for v in args.variants]), adapter
        )
        print("Campaign: " + str(campaign.id), flush=True)
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            detail = campaign_detail(campaign.id)
            if args.output:
                path = Path(args.output)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(detail, indent=2), encoding="utf-8")
            if detail and detail["status"] in ("finished", "failed", "cancelled"):
                print(json.dumps(detail, indent=2))
                return 0 if detail["status"] == "finished" else 1
            await asyncio.sleep(1)
        print(
            "Campaign observation timed out; cancelling on shutdown. Inspect "
            "persisted job evidence."
        )
        return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--variants", nargs="+", choices=["A", "B", "C", "D"], default=["D"])
    parser.add_argument("--output")
    parser.add_argument("--calibrate", metavar="TASK_ID")
    parser.add_argument("--timeout", type=int, default=3600)
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
