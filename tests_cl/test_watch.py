# CL (Claude, Anthropic) — 2026-12-06 — tests for cl_lab.watch (fail-closed verdict logic and event scan, offline)
import base64
import hashlib
import json
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

from cl_lab import watch

ROOT = Path(__file__).parents[1]
NOW = datetime(2026, 10, 4, 12, tzinfo=timezone.utc)
OK = dict(conclusion="success", at="2026-10-04T12:00:00Z", sha="abc1234", url="u", event="push")
CLEAN_POLICY = {"components": {**{key: {"max_age_s": 7200} for key in
                                  ("canonical_gate", "engine_event_contract", "engine_tests")},
                               "peer_packet": {"max_age_s": 1800}},
                "delivery": {}}


def _counts(attempted, succeeded):
    return {"attempted": attempted, "succeeded": succeeded}


def _state(**over):
    st = dict(canonical_gate=OK, engine_event_contract=OK, engine_tests=OK,
              peer_packet_age_s=60, malformed_events=[],
              scheduled_runs_24h={"canonical_gate": _counts(1, 1),
                                  "interrepo-peer-intelligence": _counts(0, 0),
                                  "restored-five-durability-watchdog": _counts(144, 144)})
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
                scheduled_runs_24h={"canonical_gate": _counts(0, 0),
                                    "interrepo-peer-intelligence": _counts(0, 0),
                                    "restored-five-durability-watchdog": _counts(0, 0)})
    st["automatic_delivery_24h"] = {"canonical_gate": {
        "scheduled": 0, "automatic_fallback": 0, "succeeded": 0, "max_gap_s": 86400,
    }}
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


def test_peer_packet_bound_is_policy_driven_and_overridable():
    policy = {"components": {**CLEAN_POLICY["components"],
                            "peer_packet": {"max_age_s": 60}}, "delivery": {}}
    v, r = watch.assess(_state(peer_packet_age_s=61), now=NOW, policy=policy)
    assert v == "RED"
    assert any("exceeds 60" in reason for reason in r)

    missing = {"components": {key: row for key, row in CLEAN_POLICY["components"].items()
                              if key != "peer_packet"}, "delivery": {}}
    v, r = watch.assess(_state(peer_packet_age_s=1), now=NOW, policy=missing)
    assert v == "UNKNOWN"
    assert any("no freshness bound" in reason for reason in r)


def test_delivery_floor_counts_successes_and_reports_attempts():
    policy = {"components": CLEAN_POLICY["components"],
              "delivery": {"watchdog": {"mode": "scheduled", "delivery_floor_24h": 144}}}
    st = _state(scheduled_runs_24h={"watchdog": _counts(300, 143)})
    v, r = watch.assess(st, now=NOW, policy=policy)
    assert v == "RED"
    assert any("143 successful" in reason and "attempted 300" in reason for reason in r)

    healthy = _state(scheduled_runs_24h={"watchdog": _counts(300, 144)})
    assert watch.assess(healthy, now=NOW, policy=policy) == ("GREEN", [])


def test_scheduled_query_counts_only_successful_completed_runs(monkeypatch):
    paths = []

    def fake(path, token=None, method="GET", body=None):
        paths.append(path)
        return {"total_count": 9}

    monkeypatch.setattr(watch, "_api", fake)
    got = watch.scheduled_runs_24h("r", "w.yml", token="t", now=NOW)
    assert got == {"attempted": 9, "succeeded": 9}
    assert len(paths) == 2
    assert all("event=schedule" in path and "created=2026-10-03T12:00:01Z..2026-10-04T12:00:00Z" in path for path in paths)
    assert any("status=success" in path for path in paths)


def test_shared_parser_rejects_naive_timestamps_everywhere():
    from icarus_engine.timeutil import parse_aware_utc

    assert parse_aware_utc("2026-10-04T12:00:00") is None
    assert parse_aware_utc("2026-10-04T12:00:00Z") == NOW
    assert watch._age_s("2026-10-04T12:00:00", NOW) is None
    assert watch._age_s("2026-10-04T12:00:00+00:00", NOW) == 0.0


def _runs_payload(path):
    return {"workflow_runs": [{"conclusion": "success", "created_at": "2026-10-04T12:00:00Z",
                               "html_url": "u", "event": "schedule", "head_sha": "abc", "head_branch": "main",
                               "head_repository": {"full_name": path.split("/actions/")[0].removeprefix("/repos/")}}]}


def test_canonical_gate_schedule_is_derived_from_the_sibling_repo(monkeypatch):
    content = base64.b64encode(
        b'on:\n  schedule:\n    - cron: "0 */6 * * *"\n').decode()

    def fake(path, token=None, method="GET", body=None):
        if "/contents/" in path:
            assert "reppiks490/Icarus" in path
            assert "ref=main" in path
            return {"encoding": "base64", "content": content}
        if "event=schedule" in path:
            return {"total_count": 4}
        return _runs_payload(path)

    monkeypatch.setattr(watch, "_api", fake)
    st = watch.collect(str(ROOT), token="t", now=NOW)
    row = st["policy"]["delivery"]["canonical_gate"]
    assert row["schedule_derivation"] == "remote"
    assert row["expected_runs_24h"] == 4
    assert row["delivery_floor_24h"] == 2
    assert row["schedule_fallback_reason"] is None
    assert st["schedule_derivation"]["canonical_gate"]["schedule_fallback_reason"] is None


def test_canonical_gate_remote_failure_falls_back_visibly(monkeypatch):
    def fake(path, token=None, method="GET", body=None):
        if "/contents/" in path:
            raise urllib.error.HTTPError(path, 503, "unavailable", {}, None)
        if "event=schedule" in path:
            return {"total_count": 1}
        return _runs_payload(path)

    monkeypatch.setattr(watch, "_api", fake)
    st = watch.collect(str(ROOT), token="t", now=NOW)
    row = st["policy"]["delivery"]["canonical_gate"]
    assert row["delivery_floor_24h"] == 2
    assert row["schedule_derivation"] == "default-fallback"
    assert "HTTPError" in row["schedule_fallback_reason"]
    assert st["schedule_derivation"]["canonical_gate"]["schedule_derivation"] == "default-fallback"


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
    assert watch.malformed_events(str(tmp_path)) == [
        "b.json: missing at_utc,surface", "o.json: missing at_utc,surface",
    ]


def test_invalid_numeric_evidence_cannot_report_green():
    policy = {"components": CLEAN_POLICY["components"],
              "delivery": {"watchdog": {"mode": "scheduled", "delivery_floor_24h": 2}}}
    for age in (float("nan"), float("inf"), float("-inf")):
        assert watch.assess(_state(peer_packet_age_s=age), now=NOW, policy=CLEAN_POLICY)[0] == "UNKNOWN"
    for counts in ({"attempted": 0, "succeeded": 2}, {"attempted": -1, "succeeded": -1},
                   {"succeeded": 2}, {"attempted": True, "succeeded": 2}):
        st = _state(scheduled_runs_24h={"watchdog": counts})
        assert watch.assess(st, now=NOW, policy=policy)[0] == "UNKNOWN"
    st = _state(scheduled_runs_24h={"watchdog": _counts(2, 2)})
    assert watch.assess(st, now=NOW, policy=policy) == ("GREEN", [])


def test_nonfinite_policy_bounds_are_unknown():
    for bound in (float("nan"), float("inf"), float("-inf")):
        for key in ("canonical_gate", "peer_packet"):
            policy = {"components": {**CLEAN_POLICY["components"], key: {"max_age_s": bound}}, "delivery": {}}
            assert watch.assess(_state(), now=NOW, policy=policy)[0] == "UNKNOWN"


def test_missing_required_policy_components_are_unknown():
    for key in ("canonical_gate", "engine_event_contract", "engine_tests"):
        policy = {"components": {k: v for k, v in CLEAN_POLICY["components"].items() if k != key}, "delivery": {}}
        verdict, reasons = watch.assess(_state(), now=NOW, policy=policy)
        assert verdict == "UNKNOWN"
        assert any(key in reason for reason in reasons)
    assert watch.assess(_state(), now=NOW, policy={})[0] == "UNKNOWN"


def test_subsecond_future_is_red():
    future = {**OK, "at": "2026-10-04T12:00:00.000001Z"}
    assert watch.assess(_state(canonical_gate=future), now=NOW, policy=CLEAN_POLICY)[0] == "RED"


def test_subsecond_stale_is_red():
    stale = {**OK, "at": "2026-10-04T09:59:59.999999Z"}
    assert watch.assess(_state(canonical_gate=stale), now=NOW, policy=CLEAN_POLICY)[0] == "RED"


def test_required_workflow_cannot_be_reclassified_as_input():
    policy = {"components": {**CLEAN_POLICY["components"],
              "engine_tests": {"mode": "input", "max_age_s": 7200}}, "delivery": {}}
    assert watch.assess(_state(engine_tests=None), now=NOW, policy=policy)[0] == "UNKNOWN"


def test_invalid_delivery_policy_returns_unknown():
    for delivery in ([], "invalid", {"bad": None}, {"bad": []}):
        policy = {**CLEAN_POLICY, "delivery": delivery}
        assert watch.assess(_state(), now=NOW, policy=policy)[0] == "UNKNOWN"


def test_invalid_state_returns_unknown():
    for state in (None, [], "invalid"):
        assert watch.assess(state, now=NOW, policy=CLEAN_POLICY)[0] == "UNKNOWN"


def test_event_scan_reports_unattributable_and_nonobject_records(tmp_path):
    interface = tmp_path / "automation_intelligence/mcp_interface"
    events = interface / "events"
    events.mkdir(parents=True)
    (interface / "contract.json").write_text(json.dumps({"required_fields": ["source", "at_utc"]}))
    (interface / "icarus_consumer_contract.json").write_text(json.dumps({"accepted_sources": ["FLOW"]}))
    for name, value in (("array", []), ("blank", {"source": " ", "at_utc": "t"}),
                        ("missing", {}), ("unknown", {"source": "OTHER"})):
        (events / f"{name}.json").write_text(json.dumps(value))
    assert watch.malformed_events(str(tmp_path)) == [
        "array.json: invalid event shape", "blank.json: missing source",
        "missing.json: missing at_utc,source", "unknown.json: missing at_utc",
    ]


def test_malformed_contract_shapes_make_the_scan_unavailable(tmp_path):
    interface = tmp_path / "automation_intelligence/mcp_interface"
    (interface / "events").mkdir(parents=True)
    producer = {"required_fields": ["source"]}
    consumer = {"accepted_sources": ["FLOW"]}
    cases = [(None, consumer), (producer, []), ({"required_fields": []}, consumer),
             (producer, {"accepted_sources": []}), (producer, {"accepted_sources": "FLOW"}),
             (producer, {**consumer, "event_validation": []}),
             (producer, {**consumer, "event_validation": {"legacy_relaxed_blob_shas": [None]}})]
    for prod, cons in cases:
        (interface / "contract.json").write_text(json.dumps(prod))
        (interface / "icarus_consumer_contract.json").write_text(json.dumps(cons))
        problems = watch.malformed_events(str(tmp_path))
        assert problems and problems[0].startswith("contract unreadable")
        assert watch.assess(_state(malformed_events=problems), now=NOW, policy=CLEAN_POLICY)[0] == "UNKNOWN"


def test_nonobject_peer_packet_has_unknown_age(tmp_path):
    peer = tmp_path / watch.PEER
    peer.parent.mkdir(parents=True)
    peer.write_text("[]")
    assert watch.packet_age(str(tmp_path), NOW) is None
