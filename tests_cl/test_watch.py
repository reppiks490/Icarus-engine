# CL (Claude, Anthropic) — 2026-12-06 — tests for cl_lab.watch (fail-closed verdict logic and event scan, offline)
import hashlib
import json
from datetime import datetime, timezone

from cl_lab import watch

NOW = datetime(2026, 10, 4, 12, tzinfo=timezone.utc)
OK = dict(conclusion="success", at="2026-10-04T12:00:00Z", sha="abc1234", url="u", event="push")
CLEAN_POLICY = {"components": {key: {"max_age_s": 7200} for key in
                               ("canonical_gate", "engine_event_contract", "engine_tests")},
                "delivery": {}}


def _state(**over):
    st = dict(canonical_gate=OK, engine_event_contract=OK, engine_tests=OK,
              peer_packet_age_s=60, malformed_events=[],
              scheduled_runs_24h={"canonical_gate": 1, "interrepo-peer-intelligence": 0,
                                  "restored-five-durability-watchdog": 144})
    st.update(over)
    return st


def test_verdicts():
    assert watch.assess(_state(), now=NOW, policy=CLEAN_POLICY) == ("GREEN", [])
    assert watch.assess(_state(peer_packet_age_s=3557), now=NOW, policy=CLEAN_POLICY)[0] == "RED"
    v, r = watch.assess({**_state(), "canonical_gate": {**OK, "conclusion": "failure"},
                         "malformed_events": ["x"]}, now=NOW, policy=CLEAN_POLICY)
    assert v == "RED" and len(r) == 2


def test_chained_delivery_is_unknown_not_green():
    v, r = watch.assess(_state(), now=NOW)
    assert v == "UNKNOWN"
    assert any("chained" in reason for reason in r)


def test_year_old_success_with_zero_scheduled_runs_is_not_green():
    old = {**OK, "at": "2025-10-04T12:00:00Z"}
    st = _state(canonical_gate=old, engine_event_contract=old, engine_tests=old,
                scheduled_runs_24h={"canonical_gate": 0, "interrepo-peer-intelligence": 0,
                                    "restored-five-durability-watchdog": 0})
    v, r = watch.assess(st, now=NOW)
    assert v == "RED"
    assert any("old" in reason for reason in r)
    assert any("delivery" in reason and "below floor" in reason for reason in r)


def test_future_packet_age_is_not_green():
    v, r = watch.assess(_state(peer_packet_age_s=-86400), now=NOW)
    assert v == "RED"
    assert any("future" in reason for reason in r)


def test_naive_packet_timestamp_is_unknown_and_does_not_crash(tmp_path):
    peer = tmp_path / "automation_intelligence/interrepo/latest.json"
    peer.parent.mkdir(parents=True)
    peer.write_text(json.dumps({"observed_at": "2026-10-04T12:00:00"}))
    age = watch.packet_age(str(tmp_path), NOW)
    assert age is None
    v, r = watch.assess(_state(peer_packet_age_s=age), now=NOW)
    assert v != "GREEN"
    assert any("peer packet" in reason for reason in r)


def test_missing_events_directory_is_unknown_not_green(tmp_path):
    mi = tmp_path / "automation_intelligence/mcp_interface"
    mi.mkdir(parents=True)
    (mi / "contract.json").write_text(json.dumps({"required_fields": []}))
    (mi / "icarus_consumer_contract.json").write_text(json.dumps({"accepted_sources": []}))
    bad = watch.malformed_events(str(tmp_path))
    assert bad == ["events directory missing"]
    v, r = watch.assess(_state(malformed_events=bad), now=NOW)
    assert v == "UNKNOWN"
    assert any("event scan" in reason for reason in r)


def test_missing_component_is_unknown_not_red():
    v, r = watch.assess(_state(canonical_gate=None), now=NOW)
    assert v == "UNKNOWN"
    assert any("canonical_gate" in reason and "absent" in reason for reason in r)


def test_sync_issue_does_not_close_a_green_verdict_carrying_reasons(monkeypatch):
    calls = []

    def fake(path, token=None, method="GET", body=None):
        calls.append((path, method, body))
        if method == "GET":
            return [{"number": 7, "title": watch.ISSUE_TITLE}]
        return {}

    monkeypatch.setattr(watch, "_api", fake)
    out = watch.sync_issue({"verdict": "GREEN", "reasons": ["missing input"],
                            "checked_at": "2026-12-06T00:00:00+00:00"},
                           "reppiks490/Icarus-engine", "t")
    assert out == "updated"
    assert not any(method == "PATCH" and (body or {}).get("state") == "closed"
                   for _, method, body in calls)
    assert not any("/comments" in path for path, _, _ in calls)


def test_sync_issue_keeps_unknown_open(monkeypatch):
    calls = []

    def fake(path, token=None, method="GET", body=None):
        calls.append((path, method, body))
        if method == "GET":
            return [{"number": 7, "title": watch.ISSUE_TITLE}]
        return {}

    monkeypatch.setattr(watch, "_api", fake)
    assert watch.sync_issue({"verdict": "UNKNOWN", "reasons": ["input missing"],
                              "checked_at": "2026-12-06T00:00:00+00:00"},
                            "reppiks490/Icarus-engine", "t") == "updated"
    assert not any(method == "PATCH" and (body or {}).get("state") == "closed"
                   for _, method, body in calls)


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
