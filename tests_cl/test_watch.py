# CL (Claude, Anthropic) — 2026-10-04 — tests for cl_lab.watch (verdict logic and event-contract scan, offline)
import hashlib
import json
import os
from datetime import datetime, timezone

from cl_lab import watch

OK = dict(conclusion="success", at="2026-10-04T12:00:00Z", sha="abc1234", url="u", event="push")


def test_verdicts():
    st = dict(canonical_gate=OK, engine_event_contract=OK, engine_tests=OK, peer_packet_age_s=60, malformed_events=[])
    assert watch.assess(st) == ("GREEN", [])
    assert watch.assess({**st, "peer_packet_age_s": 3557})[0] == "DEGRADED"
    v, r = watch.assess({**st, "canonical_gate": {**OK, "conclusion": "failure"}, "malformed_events": ["x"]})
    assert v == "RED" and len(r) == 2


def _blob(raw):
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()


def test_malformed_scan_honours_contract_and_exact_legacy(tmp_path):
    mi = tmp_path / "automation_intelligence/mcp_interface"
    (mi / "events").mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({"required_fields": ["event_id", "at_utc", "surface"]}))
    good = json.dumps({"event_id": "a", "at_utc": "t", "surface": "s", "source": "FLOW_AUTOMATION"}).encode()
    bad = json.dumps({"event_id": "b", "source": "OMEGA_AUTOMATION"}).encode()
    legacy = json.dumps({"event_id": "c", "source": "AION_AUTOMATION"}).encode()
    other = json.dumps({"event_id": "d", "source": "SOMEONE_ELSE"}).encode()
    for n, raw in (("g.json", good), ("b.json", bad), ("l.json", legacy), ("o.json", other)):
        (mi / "events" / n).write_bytes(raw)
    (mi / "icarus_consumer_contract.json").write_text(json.dumps({
        "accepted_sources": ["FLOW_AUTOMATION", "OMEGA_AUTOMATION", "AION_AUTOMATION"],
        "event_validation": {"legacy_relaxed_blob_shas": [_blob(legacy)]}}))
    assert watch.malformed_events(str(tmp_path)) == ["b.json: missing at_utc,surface"]


def test_event_without_source_is_never_silently_accepted(tmp_path):
    """An event with no source cannot be attributed to any producer.

    The accepted-source scoping must not turn an unattributable event into a
    silent pass: the producer contract requires `source`, so its absence is a
    contract violation regardless of which sources this consumer ingests.
    """
    mi = tmp_path / "automation_intelligence/mcp_interface"
    (mi / "events").mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({"required_fields": ["event_id", "at_utc", "surface", "source"]}))
    (mi / "icarus_consumer_contract.json").write_text(json.dumps({
        "accepted_sources": ["FLOW_AUTOMATION"],
        "event_validation": {"legacy_relaxed_blob_shas": []}}))
    (mi / "events" / "orphan.json").write_text(json.dumps({"event_id": "x", "surface": "s"}))
    (mi / "events" / "blank.json").write_text(json.dumps({"event_id": "y", "at_utc": "t", "surface": "s", "source": "  "}))
    assert watch.malformed_events(str(tmp_path)) == [
        "blank.json: missing source",
        "orphan.json: missing at_utc,source",
    ]


def test_future_dated_peer_packet_cannot_be_fresh(tmp_path):
    """A clock-skewed or future stamped packet must not count as fresh."""
    mi = tmp_path / "automation_intelligence/interrepo"
    mi.mkdir(parents=True)
    (mi / "latest.json").write_text(json.dumps({"observed_at": "2999-01-01T00:00:00Z"}))
    age = watch.packet_age(str(tmp_path), datetime.now(timezone.utc))
    assert age is not None and age < 0
    st = dict(canonical_gate=OK, engine_event_contract=OK, engine_tests=OK,
              peer_packet_age_s=age, malformed_events=[])
    assert watch.assess(st)[0] != "GREEN"


def test_naive_packet_timestamp_is_not_treated_as_fresh(tmp_path):
    """Naive stamps used to crash the monitor; they must read as unknown age."""
    mi = tmp_path / "automation_intelligence/interrepo"
    mi.mkdir(parents=True)
    (mi / "latest.json").write_text(json.dumps({"observed_at": "2026-12-06T00:00:00"}))
    assert watch.packet_age(str(tmp_path), datetime.now(timezone.utc)) is None


def test_empty_accepted_sources_cannot_disable_the_scan(tmp_path):
    """An empty consumer list would skip every named-source event."""
    mi = tmp_path / "automation_intelligence/mcp_interface"
    (mi / "events").mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({"required_fields": ["event_id", "source"]}))
    (mi / "icarus_consumer_contract.json").write_text(json.dumps({"accepted_sources": []}))
    (mi / "events" / "e.json").write_text(json.dumps({"source": "SOME_NEW_AGENT", "event_id": "e1"}))
    out = watch.malformed_events(str(tmp_path))
    assert any("accepted_sources" in r for r in out), out


def test_non_object_event_is_reported_instead_of_crashing(tmp_path):
    mi = tmp_path / "automation_intelligence/mcp_interface"
    (mi / "events").mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({"required_fields": ["event_id"]}))
    (mi / "icarus_consumer_contract.json").write_text(json.dumps({"accepted_sources": ["FLOW_AUTOMATION"]}))
    (mi / "events" / "arr.json").write_text("[1, 2, 3]")
    assert watch.malformed_events(str(tmp_path)) == ["arr.json: invalid event shape"]


def test_missing_events_directory_is_reported(tmp_path):
    mi = tmp_path / "automation_intelligence/mcp_interface"
    mi.mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({"required_fields": ["event_id"]}))
    (mi / "icarus_consumer_contract.json").write_text(json.dumps({"accepted_sources": ["FLOW_AUTOMATION"]}))
    assert watch.malformed_events(str(tmp_path)) == [
        "events directory missing: automation_intelligence/mcp_interface/events"
    ]
