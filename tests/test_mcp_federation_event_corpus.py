from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from cl_lab import watch
from icarus_engine.federation_event_contract import scan


ROOT = Path(__file__).resolve().parents[1]
EVENT_ROOT = ROOT / "automation_intelligence" / "mcp_interface" / "events"


def _git_blob_sha(raw: bytes) -> str:
    return hashlib.sha1(f"blob {len(raw)}\0".encode("ascii") + raw).hexdigest()


def test_federated_agent_event_corpus_matches_declared_contract():
    producer = json.loads(
        (ROOT / "automation_intelligence" / "mcp_interface" / "contract.json")
        .read_text(encoding="utf-8")
    )
    consumer = json.loads(
        (ROOT / "automation_intelligence" / "mcp_interface" / "icarus_consumer_contract.json")
        .read_text(encoding="utf-8")
    )

    accepted_sources = set(consumer["accepted_sources"])
    accepted_categories = set(consumer["accepted_categories"])
    required_fields = set(producer["required_fields"])
    legacy = set(consumer["event_validation"]["legacy_relaxed_blob_shas"])
    seen_legacy: set[str] = set()

    for path in sorted(EVENT_ROOT.glob("*.json")):
        raw = path.read_bytes()
        blob_sha = _git_blob_sha(raw)
        event = json.loads(raw)
        source = str(event.get("source") or "").strip().upper()
        if source not in accepted_sources:
            continue

        schema = event.get("schema_version", event.get("schema"))
        assert schema == consumer["event_schema"], path.name
        assert event.get("execution_authorized") is False, path.name
        assert str(event.get("category") or "").strip().upper() in accepted_categories, path.name

        missing = sorted(required_fields.difference(event))
        if missing:
            assert blob_sha in legacy, (
                f"{path.name} omits required producer fields {missing} without an exact "
                "legacy Git-blob exception"
            )
            seen_legacy.add(blob_sha)

    assert seen_legacy == legacy, (
        "legacy federation blob exceptions must correspond exactly to currently "
        "present nonconforming accepted-source events"
    )

    # The independent assertions above retain the original ingest invariants.
    # The shared scanner additionally guards every source, including records
    # that the consumer does not ingest. No missing-source finding is waived.
    result = scan(ROOT)
    assert result["unreadable"] is False
    assert result["events_missing"] is False
    assert result["problems"] == []
    assert [record["name"] for record in result["events"]] == [
        path.name for path in sorted(EVENT_ROOT.glob("*.json"))
    ]
    assert result["events"], "the recorded corpus must not silently disappear"
    for record in result["events"]:
        assert record["reasons"] == [], (record["name"], record["reasons"])
    assert len(legacy) == 4
    assert set(result["legacy"]) == set(result["seen_legacy"]) == legacy


def _event_scan_fixture(tmp_path, *, strict=True):
    interface = tmp_path / "automation_intelligence/mcp_interface"
    events = interface / "events"
    events.mkdir(parents=True)
    producer = {"required_fields": ["source", "at_utc", "execution_authorized"],
                "required_categories": ["AUDIT"]}
    consumer = {"accepted_sources": ["FLOW"], "accepted_categories": ["AUDIT"],
                "event_schema": "icarus-mcp-event-v1",
                "event_validation": {"strict_v1_required_fields": strict,
                                     "legacy_relaxed_blob_shas": []}}
    (interface / "contract.json").write_text(json.dumps(producer), encoding="utf-8")
    (interface / "icarus_consumer_contract.json").write_text(json.dumps(consumer), encoding="utf-8")
    return interface, events, producer, consumer


def test_unlisted_source_cannot_hide_authority_or_category(tmp_path):
    _, events, _, _ = _event_scan_fixture(tmp_path)
    (events / "unlisted.json").write_text(json.dumps({
        "source": "OTHER", "at_utc": "2026-12-09T00:00:00Z",
        "execution_authorized": True, "category": "PROFIT"}), encoding="utf-8")
    bad = watch.malformed_events(str(tmp_path))
    assert len(bad) == 1
    assert "execution_authorized is not false" in bad[0]
    assert "category PROFIT is not one of AUDIT" in bad[0]


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("source", [None, " ", 7, True, [], {"name": "FLOW"}])
def test_source_attribution_is_universal_and_requires_text(tmp_path, strict, source):
    _, events, _, _ = _event_scan_fixture(tmp_path, strict=strict)
    event = {"source": source, "at_utc": "t", "execution_authorized": False}
    (events / "unattributed.json").write_text(json.dumps(event), encoding="utf-8")
    bad = watch.malformed_events(str(tmp_path))
    assert len(bad) == 1 and "source" in bad[0]


def test_strict_flag_controls_only_extra_producer_required_fields(tmp_path):
    interface, events, _, consumer = _event_scan_fixture(tmp_path, strict=False)
    event = {"source": "OTHER", "execution_authorized": False}
    (events / "other.json").write_text(json.dumps(event), encoding="utf-8")
    assert watch.malformed_events(str(tmp_path)) == []
    consumer["event_validation"]["strict_v1_required_fields"] = True
    (interface / "icarus_consumer_contract.json").write_text(json.dumps(consumer), encoding="utf-8")
    assert watch.malformed_events(str(tmp_path)) == ["other.json: missing at_utc"]


def test_relaxed_fields_and_legacy_never_excuse_declared_authority(tmp_path):
    interface, events, _, consumer = _event_scan_fixture(tmp_path, strict=False)
    raw = json.dumps({"source": "OTHER"}).encode()
    (events / "legacy.json").write_bytes(raw)
    consumer["event_validation"]["legacy_relaxed_blob_shas"] = [_git_blob_sha(raw)]
    (interface / "icarus_consumer_contract.json").write_text(json.dumps(consumer), encoding="utf-8")
    bad = watch.malformed_events(str(tmp_path))
    assert bad == ["legacy.json: execution_authorized is not false (None)"]


def test_exact_legacy_only_excuses_omitted_fields_not_attribution(tmp_path):
    interface, events, _, consumer = _event_scan_fixture(tmp_path)
    raw = json.dumps({"execution_authorized": False}).encode()
    (events / "legacy.json").write_bytes(raw)
    consumer["event_validation"]["legacy_relaxed_blob_shas"] = [_git_blob_sha(raw)]
    (interface / "icarus_consumer_contract.json").write_text(json.dumps(consumer), encoding="utf-8")
    assert watch.malformed_events(str(tmp_path)) == ["legacy.json: missing source"]


@pytest.mark.parametrize("role,key,value", [
    ("producer", "required_fields", 1),
    ("producer", "required_fields", "source"),
    ("producer", "required_fields", ["source", None]),
    ("producer", "required_categories", []),
    ("producer", "required_categories", "AUDIT"),
    ("consumer", "accepted_sources", 1),
    ("consumer", "accepted_sources", ["FLOW", 1]),
    ("consumer", "accepted_categories", ["AUDIT", None]),
    ("consumer", "event_validation", [1]),
    ("consumer", "event_validation", {"strict_v1_required_fields": 0}),
    ("consumer", "event_validation", {"strict_v1_required_fields": "false"}),
    ("consumer", "event_validation", {"legacy_relaxed_blob_shas": ["not-a-blob"]}),
    ("consumer", "event_schema", []),
    ("consumer", "accepted_statuses", 1),
])
def test_invalid_declared_contract_fields_are_unavailable(tmp_path, role, key, value):
    interface, _, producer, consumer = _event_scan_fixture(tmp_path)
    document = producer if role == "producer" else consumer
    document[key] = value
    filename = "contract.json" if role == "producer" else "icarus_consumer_contract.json"
    (interface / filename).write_text(json.dumps(document), encoding="utf-8")
    bad = watch.malformed_events(str(tmp_path))
    assert bad and bad[0].startswith("contract unreadable")


@pytest.mark.parametrize("payload", [
    '{"source":"OTHER","at_utc":"t","execution_authorized":true,"execution_authorized":false}',
    '{"source":"OTHER","at_utc":"t","execution_authorized":false,"evidence":{"value":1,"value":2}}',
    '{"source":"OTHER","at_utc":"t","execution_authorized":false,"evidence":NaN}',
    '{"source":"OTHER","at_utc":"t","execution_authorized":false,"evidence":1e9999}',
])
def test_ambiguous_or_nonfinite_event_json_is_rejected(tmp_path, payload):
    _, events, _, _ = _event_scan_fixture(tmp_path)
    (events / "ambiguous.json").write_text(payload, encoding="utf-8")
    assert watch.malformed_events(str(tmp_path)) == ["ambiguous.json: invalid JSON"]


def test_duplicate_contract_keys_cannot_disable_rules(tmp_path):
    interface, _, _, _ = _event_scan_fixture(tmp_path)
    (interface / "contract.json").write_text(
        '{"required_fields":["source","at_utc"],"required_fields":["source"]}', encoding="utf-8")
    bad = watch.malformed_events(str(tmp_path))
    assert bad and bad[0].startswith("contract unreadable")


def test_event_directory_read_failure_stays_unavailable(tmp_path, monkeypatch):
    from icarus_engine import federation_event_contract as contract

    _, events, _, _ = _event_scan_fixture(tmp_path)
    original = contract.os.listdir

    def denied(path):
        if Path(path) == events:
            raise PermissionError("fixture denial")
        return original(path)

    monkeypatch.setattr(contract.os, "listdir", denied)
    bad = watch.malformed_events(str(tmp_path))
    assert bad == ["events directory unreadable"]
