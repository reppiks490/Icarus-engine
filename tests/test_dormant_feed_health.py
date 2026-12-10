import json
from datetime import datetime, timedelta, timezone
import pytest
from tools import data_sentinel as ds

NOW = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)

def report(tmp_path, **overrides):
    feed = dict(kind="databento", selected=False, status="cached",
                error="root not in CL_DATABENTO_ROOTS",
                integrity={"rows": 100, "last": (NOW - timedelta(hours=72)).isoformat()})
    feed.update(overrides)
    path = tmp_path / "automation_intelligence/cl_lab/feeds_manifest.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"feeds": {"databento_nq_5m": feed}}))
    return ds.cl_feeds(tmp_path, NOW)[0]

def test_intentionally_dormant_old_cache_is_stale_not_failed(tmp_path):
    row = report(tmp_path)
    assert row["verdict"] == "STALE"
    assert row["collection_state"] == "DORMANT_ALLOWLIST"
    assert row["rows"] == 100 and row["age_h"] == 72
    assert "not selected" in row["why"].lower()

def test_recent_dormant_cache_is_not_live(tmp_path):
    row = report(tmp_path, integrity={"rows": 100, "last": (NOW - timedelta(hours=1)).isoformat()})
    assert row["verdict"] == "DEGRADED"
    assert row["collection_state"] == "DORMANT_ALLOWLIST"

def test_dormant_no_cache_is_blocked_not_failed(tmp_path):
    row = report(tmp_path, status="configured_dormant", integrity={"rows": 0, "last": None})
    assert row["verdict"] == "BLOCKED"
    assert row["collection_state"] == "DORMANT_ALLOWLIST"

@pytest.mark.parametrize("stamp", [None, "invalid", 123, (NOW + timedelta(seconds=1)).isoformat(), "2026-12-03T10:00:00"])
def test_dormant_unverifiable_timestamp_does_not_claim_freshness(tmp_path, stamp):
    row = report(tmp_path, integrity={"rows": 100, "last": stamp})
    assert row["verdict"] == "UNKNOWN"
    assert row["age_h"] is None
    assert row["collection_state"] == "DORMANT_ALLOWLIST"

@pytest.mark.parametrize("overrides", [
    {"status": "error"},
    {"selected": True},
    {"error": "invalid CL_DATABENTO_ROOTS"},
    {"kind": "coinbase"},
    {"status": "blocked"},
])
def test_real_or_unproven_failure_is_not_reclassified(tmp_path, overrides):
    row = report(tmp_path, **overrides)
    assert row["verdict"] == "FAILING"
    assert row.get("collection_state") != "DORMANT_ALLOWLIST"

def test_existing_healthy_active_feed_unchanged(tmp_path):
    row = report(tmp_path, selected=True, status="ok", error=None)
    assert row["verdict"] == "OK"

def test_collection_state_change_triggers_receipt_refresh():
    old = dict(generated_at=NOW.isoformat(), sources=[dict(source="feed:x", verdict="STALE")])
    new = dict(generated_at=NOW.isoformat(), sources=[dict(source="feed:x", verdict="STALE", collection_state="DORMANT_ALLOWLIST")])
    assert ds.changed(old, new)
