"""Contract checks for the shipped peer-export heartbeat."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone


from tests_engine.test_interrepo_bridge import _commit_fixture, _fixture_root


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/interrepo-peer-intelligence.yml"
PRODUCERS = ("provider-exhaustive-collection", "native-five-research")


def test_every_peer_workflow_entry_point_continues_the_heartbeat() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")

    # Immediate-refresh dependencies remain, but they are no longer the
    # freshness clock.
    assert "  workflow_run:\n" in text
    for producer in PRODUCERS:
        assert producer in text
    assert "  push:\n" in text
    assert "  schedule:\n" in text
    assert "  workflow_dispatch:\n" in text

    # Every entry point is chain-mode and dispatches a successor. A skipped
    # job still consumes the single pending concurrency slot, which could
    # strand the chain when the active run ends, so there must be no
    # job-level skip.
    assert "CHAIN_MODE: ${{ inputs.mode != 'single' }}" in text
    dispatch = (
        "gh workflow run interrepo-peer-intelligence.yml "
        "--repo \"$GITHUB_REPOSITORY\" --ref main -f mode=chain"
    )
    assert dispatch in text
    # The successor must be queued before the first export and before any
    # checkout/setup step, so a failed checkout, Python install, or export still
    # leaves a replacement waiting instead of lapsing the unchanged 1800 s
    # consumer bound until the next (demonstrably throttled) schedule fires.
    dispatch_at = text.index(dispatch)
    first_export_at = text.index("\n          refresh_packet 1\n")
    assert dispatch_at < first_export_at
    assert dispatch_at < text.index("uses: actions/checkout@v4")
    # It must be the *first* step, not merely before checkout: any setup step
    # inserted ahead of it reintroduces the strandable window this closes.
    first_step = text.split("\n    steps:\n", 1)[1].lstrip().splitlines()[0]
    assert first_step.startswith("- name: Queue the successor heartbeat"), first_step
    # Scope the retry assertion to the queue step: "for attempt in 1 2 3" alone
    # also matches the push loop's "1 2 3 4 5" prefix, so it would keep passing
    # if the dispatch retry were deleted.
    queue_step_at = text.index("- name: Queue the successor heartbeat before setup can fail")
    queue_step = text[queue_step_at:text.index("- name: Check out main", queue_step_at)]
    assert "for attempt in 1 2 3; do" in queue_step
    assert "Successor dispatch attempt ${attempt} failed" in queue_step
    assert "sleep $((attempt * 5))" in queue_step
    assert 'echo "DISPATCHED=0" >> "$GITHUB_ENV"' in queue_step
    guard_at = text.index('if [ "$CHAIN_MODE" = "true" ] && [ "${DISPATCHED:-0}" != "1" ]; then')
    # The guard must run before the first export; placing it afterwards would
    # export twice in chain mode and still satisfy the substring checks.
    assert guard_at < first_export_at
    assert 'HEARTBEAT_SECONDS: "1200"' in text
    assert 'MAX_REFRESHES: "15"' in text
    assert "timeout-minutes: 350" in text
    assert "actions: write" in text
    # No job-level condition may skip the export job, which would consume the
    # single pending concurrency slot without replacing the chain. Step-level
    # conditions are indented eight spaces; four spaces is the job level.
    assert "\n    if:" not in text


def test_heartbeat_exporter_writes_real_revision_bound_packet(tmp_path) -> None:
    for producer in PRODUCERS:
        source = (ROOT / f".github/workflows/{producer}.yml").read_text(encoding="utf-8")
        # Use the name emitted by the actual producer, including its MCP persistence.
        name = source.splitlines()[0].removeprefix("name: ")
        assert name == producer
        assert "git push origin HEAD:main" in source
        assert "[skip ci]" in source

    root = _fixture_root(tmp_path)
    head = _commit_fixture(root)
    # The heartbeat drives the exporter from a loop rather than a single named
    # step, so exercise the shipped command directly with the same
    # revision-bound arguments.
    command = [
        sys.executable,
        str(ROOT / "tools/export_peer_intelligence.py"),
        "--root", ".",
        "--require-head-match",
        "--canonical-acceptance",
        "canonical-icarus/automation_intelligence/federation/icarus_engine_acceptance.json",
    ]
    before = datetime.now(timezone.utc).replace(microsecond=0)
    subprocess.run(
        command, cwd=root, check=True, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    after = datetime.now(timezone.utc)
    packet = json.loads((root / "automation_intelligence/interrepo/latest.json").read_text())
    assert packet["source_commit"] == head
    assert before <= datetime.fromisoformat(packet["observed_at"].replace("Z", "+00:00")) <= after
    assert packet["execution_authorized"] is False
    assert packet["production_decision_authorized"] is False
