# CL (Claude, Anthropic) — 2026-10-04 — tests for cl_lab.watch (verdict logic and event-contract scan, offline)
import hashlib
import json
import os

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
    # The unaccepted-source event is no longer skipped: it is structurally
    # classified like every other event (#306).
    assert watch.malformed_events(str(tmp_path)) == [
        "b.json: missing at_utc,surface",
        "o.json: missing at_utc,surface",
    ]


def test_unlisted_source_cannot_hide_execution_authorization(tmp_path):
    """The #306 bypass: an unlisted source must not skip the value rules."""
    mi = tmp_path / "automation_intelligence/mcp_interface"
    (mi / "events").mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({
        "required_fields": ["event_id", "source", "category", "execution_authorized"]}))
    (mi / "icarus_consumer_contract.json").write_text(json.dumps({
        "accepted_sources": ["FLOW_AUTOMATION"],
        "accepted_categories": ["AUDIT"],
        "event_schema": "icarus-mcp-event-v1",
        "event_validation": {"legacy_relaxed_blob_shas": []}}))
    (mi / "events" / "evil.json").write_text(json.dumps({
        "event_id": "x", "source": "UNLISTED_AUTOMATION", "category": "PROFIT",
        "execution_authorized": True, "schema_version": "not-the-contract"}))
    out = watch.malformed_events(str(tmp_path))
    assert len(out) == 1, out
    assert out[0].startswith("evil.json: "), out[0]
    assert "execution_authorized is not false" in out[0], out[0]
    assert "category PROFIT is not one of AUDIT" in out[0], out[0]


def test_strict_flag_controls_required_field_scope(tmp_path):
    """`strict_v1_required_fields` must select behaviour, not just declare intent."""
    mi = tmp_path / "automation_intelligence/mcp_interface"
    (mi / "events").mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({"required_fields": ["event_id", "source", "at_utc"]}))
    event = {"event_id": "x", "source": "SOMEONE_ELSE"}
    (mi / "events" / "u.json").write_text(json.dumps(event))
    consumer = {"accepted_sources": ["FLOW_AUTOMATION"]}
    (mi / "icarus_consumer_contract.json").write_text(json.dumps(
        {**consumer, "event_validation": {"strict_v1_required_fields": False}}))
    assert watch.malformed_events(str(tmp_path)) == []
    (mi / "icarus_consumer_contract.json").write_text(json.dumps(
        {**consumer, "event_validation": {"strict_v1_required_fields": True}}))
    assert watch.malformed_events(str(tmp_path)) == ["u.json: missing at_utc"]
