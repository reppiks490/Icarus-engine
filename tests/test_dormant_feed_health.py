import json
from datetime import datetime, timedelta, timezone

import pytest

from tools import data_sentinel as ds

NOW = datetime(2026, 12, 10, 5, tzinfo=timezone.utc)
POLICY = ds.load_sentinel_policy(env={})


def _write_feed(root, **overrides):
    feed = {
        "kind": "databento",
        "selected": False,
        "status": "cached",
        "error": "root not in CL_DATABENTO_ROOTS",
        "integrity": {"rows": 100, "last": (NOW - timedelta(hours=72)).isoformat()},
    }
    feed.update(overrides)
    manifest = root / "automation_intelligence/cl_lab/feeds_manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"feeds": {"databento_nq_5m": feed}}), encoding="utf-8")


@pytest.mark.parametrize(
    ("age", "verdict"),
    [
        (timedelta(hours=1), "DEGRADED"),
        (timedelta(hours=14), "DEGRADED"),
        (timedelta(hours=14, seconds=1), "STALE"),
        (timedelta(hours=72), "STALE"),
    ],
)
def test_excluded_cache_reports_freshness_without_claiming_delivery(tmp_path, age, verdict):
    _write_feed(tmp_path, integrity={"rows": 100, "last": (NOW - age).isoformat()})
    row = ds.cl_feeds(tmp_path, NOW, POLICY)[0]
    assert row["verdict"] == verdict
    assert row["collection_state"] == "DORMANT_ALLOWLIST"
    assert row["rows"] == 100
    assert row["age_h"] == round(age.total_seconds() / 3600, 1)
    assert "no refresh attempted" in row["why"]


def test_build_uses_shared_sentinel_cadence_override(tmp_path, monkeypatch):
    monkeypatch.setenv("CL_SENTINEL_CL_LAB_MAX_AGE_H", "6")
    _write_feed(tmp_path, integrity={"rows": 1, "last": (NOW - timedelta(hours=8)).isoformat()})
    report = ds.build(tmp_path, now=NOW)
    row = next(source for source in report["sources"] if source["source"] == "feed:databento_nq_5m")
    assert row["verdict"] == "STALE"
    assert row["collection_state"] == "DORMANT_ALLOWLIST"
    assert report["execution_authorized"] is False


def test_explicitly_empty_dormant_feed_is_blocked(tmp_path):
    _write_feed(tmp_path, status="configured_dormant", integrity={"rows": 0, "last": None})
    row = ds.cl_feeds(tmp_path, NOW, POLICY)[0]
    assert row["verdict"] == "BLOCKED"
    assert row["collection_state"] == "DORMANT_ALLOWLIST"


@pytest.mark.parametrize(
    "stamp",
    [None, 1, "invalid", "2026-12-10T04:00:00", "0001-01-01T00:00:00+01:00",
     (NOW + timedelta(seconds=1)).isoformat()],
)
def test_invalid_or_future_cache_timestamp_is_unknown(tmp_path, stamp):
    _write_feed(tmp_path, integrity={"rows": 10, "last": stamp})
    row = ds.cl_feeds(tmp_path, NOW, POLICY)[0]
    assert row["verdict"] == "UNKNOWN"
    assert row["age_h"] is None
    assert row["collection_state"] == "DORMANT_ALLOWLIST"


@pytest.mark.parametrize("integrity", [None, [], {}, {"rows": False}, {"rows": -1}, {"rows": "2"}])
def test_malformed_cache_size_is_unknown(tmp_path, integrity):
    _write_feed(tmp_path, integrity=integrity)
    row = ds.cl_feeds(tmp_path, NOW, POLICY)[0]
    assert row["verdict"] == "UNKNOWN"
    assert row["rows"] == 0


@pytest.mark.parametrize("status,rows", [("cached", 0), ("configured_dormant", 10)])
def test_inconsistent_cache_receipt_is_unknown(tmp_path, status, rows):
    _write_feed(tmp_path, status=status, integrity={"rows": rows, "last": NOW.isoformat()})
    assert ds.cl_feeds(tmp_path, NOW, POLICY)[0]["verdict"] == "UNKNOWN"


def test_missing_cadence_is_unknown_when_cache_has_rows(tmp_path):
    _write_feed(tmp_path)
    assert ds.cl_feeds(tmp_path, NOW, {})[0]["verdict"] == "UNKNOWN"


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "error"},
        {"status": "blocked"},
        {"selected": True},
        {"selected": "false"},
        {"selected": None},
        {"error": "unknown CL_DATABENTO_ROOTS: TYPO"},
        {"error": None},
        {"kind": "coinbase"},
    ],
)
def test_ambiguous_exclusions_and_real_failures_keep_their_verdict(tmp_path, overrides):
    _write_feed(tmp_path, **overrides)
    row = ds.cl_feeds(tmp_path, NOW, POLICY)[0]
    assert row["verdict"] == "FAILING"
    assert "collection_state" not in row


def test_healthy_active_feed_keeps_its_verdict(tmp_path):
    _write_feed(tmp_path, selected=True, status="ok", error=None)
    assert ds.cl_feeds(tmp_path, NOW, POLICY)[0]["verdict"] == "OK"


def test_collection_state_change_refreshes_the_receipt():
    before = {"source": "feed:x", "verdict": "STALE"}
    old = {"generated_at": NOW.isoformat(), "sources": [before]}
    new = {"generated_at": NOW.isoformat(), "sources": [{**before, "collection_state": "DORMANT_ALLOWLIST"}]}
    assert ds.changed(old, new)
