from __future__ import annotations

from pathlib import Path

from icarus_engine.federation_event_contract import classify, load_contracts, scan


ROOT = Path(__file__).resolve().parents[1]
EVENT_ROOT = ROOT / "automation_intelligence" / "mcp_interface" / "events"


def test_federated_agent_event_corpus_matches_declared_contract():
    """Every event is classified, not only the ones from accepted sources.

    Before #306 this test skipped any event whose `source` was not in
    `accepted_sources`, so an event with `execution_authorized: true`, an
    out-of-domain category and a foreign schema passed CI by naming an unlisted
    source. The shared validator now applies the producer's structural rule and
    the consumer's value rules independently of source scope; the source set
    only decides whether the consumer-ingest rule (`schema_version`) applies.
    """
    producer, consumer = load_contracts(str(ROOT))
    assert producer is not None, "producer contract unreadable"
    assert consumer is not None, "consumer contract unreadable"

    result = scan(str(ROOT))
    assert result["unreadable"] is False
    assert result["problems"] == [], result["problems"]
    assert result["events_missing"] is False, "events directory is missing; nothing was scanned"

    files = sorted(EVENT_ROOT.glob("*.json"))
    assert len(result["events"]) == len(files), "every event file must be classified"

    for record in result["events"]:
        if record["source"]:
            # accepted and unaccepted named sources alike: no violations
            assert record["reasons"] == [], (record["name"], record["source"], record["reasons"])
        else:
            # Fail-closed: an unattributable event is always a finding, and the
            # finding must name `source` so it cannot be mistaken for a clean row.
            assert record["reasons"], record["name"]
            assert any("source" in reason for reason in record["reasons"]), record

    legacy = set(result["legacy"])
    assert len(legacy) == 4, "the legacy exception set is exactly four pinned blobs"
    assert set(result["seen_legacy"]) == legacy, (
        "legacy federation blob exceptions must correspond exactly to currently "
        "present nonconforming events"
    )


def test_unlisted_source_is_not_an_escape_hatch():
    """The exact #306 bypass must be rejected on its own contents."""
    producer, consumer = load_contracts(str(ROOT))
    assert producer is not None and consumer is not None

    bypass = {
        "event_id": "20261206T000000Z-bypass",
        "at_utc": "2026-12-06T00:00:00Z",
        "category": "PROFIT",          # not in the declared category domain
        "status": "DONE",
        "severity": "LOW",
        "summary": "claims a material change without consumer review",
        "surface": "automation_intelligence",
        "source": "UNLISTED_AUTOMATION",  # not in accepted_sources
        "paths": [],
        "evidence": [],
        "execution_authorized": True,  # violates the research-only invariant
        "schema_version": "not-the-contract",
    }
    reasons = classify(bypass, "0" * 40, producer, consumer)
    assert any("execution_authorized is not false" in reason for reason in reasons), reasons
    assert any("category PROFIT is not one of" in reason for reason in reasons), reasons
