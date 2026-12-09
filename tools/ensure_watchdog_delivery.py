"""Restore a missed watchdog tick using the existing peer heartbeat."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

from icarus_engine.timeutil import parse_aware_utc

WORKFLOW = "restored-five-durability-watchdog.yml"
RUN_SPACING = timedelta(minutes=5)
COMPLETION_GRACE = timedelta(minutes=1)


def requires_dispatch(runs, repo, now):
    for run in runs:
        if run.get("head_branch") != "main" or (run.get("head_repository") or {}).get("full_name") != repo:
            continue
        if run["status"] != "completed":
            return False
        started = parse_aware_utc(run.get("created_at"))
        finished = parse_aware_utc(run.get("updated_at"))
        if started is None or finished is None or not started <= finished <= now:
            raise ValueError("watchdog history has an invalid start or completion time")
        if now - started <= RUN_SPACING or now - finished <= COMPLETION_GRACE:
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    args = parser.parse_args()
    if not args.repo:
        parser.error("--repo or GITHUB_REPOSITORY is required")
    endpoint = f"repos/{args.repo}/actions/workflows/{WORKFLOW}/runs?branch=main&per_page=25"
    runs = json.loads(subprocess.check_output(["gh", "api", endpoint], timeout=30))["workflow_runs"]
    if requires_dispatch(runs, args.repo, datetime.now(timezone.utc)):
        subprocess.run(["gh", "workflow", "run", WORKFLOW, "--repo", args.repo, "--ref", "main",
                        "-f", "origin=peer-heartbeat"], check=True, timeout=30)
        print("Requested a watchdog run after a missed tick.")
    else:
        print("The watchdog is active, started in the last five minutes, or just completed.")


if __name__ == "__main__":
    main()
