from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tools.ensure_watchdog_delivery import requires_dispatch

NOW = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
REPO = "reppiks490/Icarus-engine"


def row(*, status="completed", conclusion="success", minutes=0, repo=REPO):
    return {"head_branch": "main", "head_repository": {"full_name": repo}, "status": status,
            "conclusion": conclusion, "updated_at": (NOW - timedelta(minutes=minutes)).isoformat(),
            "created_at": (NOW - timedelta(minutes=minutes + 3)).isoformat()}


def test_requests_fallback_after_a_gap():
    assert requires_dispatch([row(conclusion="failure", minutes=6), row(minutes=6), row(repo="fork/Icarus-engine")], REPO, NOW)


def test_running_and_recent_success_prevent_duplicate_dispatch():
    assert not requires_dispatch([row(status="queued", conclusion=None)], REPO, NOW)
    assert not requires_dispatch([row(minutes=1)], REPO, NOW)
    assert not requires_dispatch([row(minutes=2, conclusion="failure")], REPO, NOW)


def test_normal_runner_time_does_not_extend_the_intended_start_cadence():
    assert requires_dispatch([row(minutes=3)], REPO, NOW)


def test_invalid_success_timestamp_is_reported():
    with pytest.raises(ValueError, match="completion time"):
        requires_dispatch([row(minutes=-1)], REPO, NOW)


def test_fallback_cannot_wake_the_peer_publisher_back_up():
    workflows = Path(".github/workflows")
    watchdog = (workflows / "restored-five-durability-watchdog.yml").read_text()
    peer = (workflows / "interrepo-peer-intelligence.yml").read_text()
    label = "Restored watchdog peer heartbeat fallback"
    assert f"inputs.origin == 'peer-heartbeat' && '{label}'" in watchdog
    assert f"github.event.workflow_run.display_title != '{label}'" in peer
    assert 'refresh_packet "$iteration"\n            ensure_watchdog' in peer
    assert 'WATCHDOG_POLL_SECONDS: "60"' in peer
    idle = peer.split('wait_for_refresh() {', 1)[1].split('request_health_assessment() {', 1)[0]
    assert 'due=$((SECONDS + HEARTBEAT_SECONDS))' in idle
    assert 'sleep "$WATCHDOG_POLL_SECONDS"\n              ensure_watchdog' in idle
    assert 'wait_for_refresh\n            refresh_packet "$iteration"' in peer
    assert 'gh workflow run cl-federation-watch.yml' in peer
