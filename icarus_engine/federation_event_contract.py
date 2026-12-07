"""Canonical validator for `icarus-mcp-event-v1` records.

Why this module exists: before it, the only enforcement lived in
`cl_lab/watch.py` and in `tests/test_mcp_federation_event_corpus.py`, and both
checked `accepted_sources` *before* looking at an event. An event that named an
unlisted source was therefore never structurally or semantically inspected by
either one — a universal escape hatch (issue #306). The producer contract says
its fields are required of **any** event, so a source filter cannot decide
whether an event is well formed; it can only decide whether the consumer
ingests it.

Rules, in the order they are applied to every event file:

1. the record must be a JSON object;
2. it must carry every producer-required field — the exact four pinned legacy
   Git blobs in `event_validation.legacy_relaxed_blob_shas` are the only
   exception, and no other blob inherits it;
3. an absent or blank `source` is always a violation naming `source`, whatever
   else the record contains (fail-closed, added in #303);
4. `execution_authorized` must be exactly `false` when present. This is the
   research-only invariant and it is checked for every source, accepted or not;
5. `category` must be in the contract's category domain
   (`accepted_categories`, else `required_categories`) when present;
6. `status` / `severity` are checked only if a domain is actually declared
   (`accepted_statuses` / `accepted_severities`). Neither contract declares one
   today, so no value domain is invented here; presence is covered by rule 2.
7. `schema_version` (or its legacy alias `schema`) is a *consumer ingest* rule,
   so it is enforced for accepted sources only. Two independent facts support
   that scope: the producer's `required_fields` never included it, and the
   historical corpus contains events outside the consumer's source set that
   predate the field.

`event_validation.strict_v1_required_fields` now selects behaviour instead of
being decorative: when true (current value) rule 2 applies to every event; when
false, rule 2 applies only to accepted sources while rules 3-5 stay universal.
"""
from __future__ import annotations

import hashlib
import json
import os

PRODUCER_PATH = "automation_intelligence/mcp_interface/contract.json"
CONSUMER_PATH = "automation_intelligence/mcp_interface/icarus_consumer_contract.json"
EVENTS_PATH = "automation_intelligence/mcp_interface/events"


def git_blob_sha(raw: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()


def load_contracts(root: str) -> tuple[dict | None, dict | None]:
    """Return (producer, consumer); either is None when unreadable."""
    out = []
    for rel in (PRODUCER_PATH, CONSUMER_PATH):
        try:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                doc = json.load(f)
            out.append(doc if isinstance(doc, dict) else None)
        except (OSError, ValueError):
            out.append(None)
    return out[0], out[1]


def contract_problems(producer: dict, consumer: dict) -> list[str]:
    """Contract-shape failures that would silently disable the scan."""
    problems = []
    if not {f for f in (producer.get("required_fields") or []) if isinstance(f, str)}:
        problems.append("producer contract: required_fields missing or empty")
    sources = {s.strip().upper() for s in (consumer.get("accepted_sources") or [])
               if isinstance(s, str) and s.strip()}
    if not sources:
        problems.append("consumer contract: accepted_sources missing or empty")
    return problems


def _domain(consumer: dict, producer: dict, consumer_key: str, producer_key: str) -> set[str]:
    values = consumer.get(consumer_key)
    if not isinstance(values, list) or not values:
        values = producer.get(producer_key)
    if not isinstance(values, list):
        return set()
    return {str(v).strip().upper() for v in values if isinstance(v, str) and str(v).strip()}


def classify(event, blob_sha: str, producer: dict, consumer: dict) -> list[str]:
    """Every reason this record violates the declared contract, source-independent."""
    reasons: list[str] = []
    validation = consumer.get("event_validation") or {}
    legacy = {str(s).lower() for s in (validation.get("legacy_relaxed_blob_shas") or [])}
    strict = validation.get("strict_v1_required_fields", True) is not False
    accepted = {s.strip().upper() for s in (consumer.get("accepted_sources") or [])
                if isinstance(s, str) and s.strip()}

    required = {f for f in (producer.get("required_fields") or []) if isinstance(f, str)}
    source = str(event.get("source") or "").strip()
    missing = sorted(required.difference(event))
    if not source and "source" not in missing:
        # An unattributable record cannot be excused by any source scope.
        missing = sorted(missing + ["source"])

    field_rule_applies = bool(missing) and (strict or source.upper() in accepted)
    if field_rule_applies and blob_sha.lower() not in legacy:
        reasons.append(f"missing {','.join(missing)}")

    if "execution_authorized" in event and event.get("execution_authorized") is not False:
        reasons.append(f"execution_authorized is not false ({event.get('execution_authorized')!r})")

    categories = _domain(consumer, producer, "accepted_categories", "required_categories")
    if categories and "category" in event:
        category = str(event.get("category") or "").strip().upper()
        if category not in categories:
            reasons.append(f"category {category or '(blank)'} is not one of {','.join(sorted(categories))}")

    statuses = _domain(consumer, producer, "accepted_statuses", "required_statuses")
    if statuses and "status" in event:
        status = str(event.get("status") or "").strip().upper()
        if status not in statuses:
            reasons.append(f"status {status or '(blank)'} is not one of {','.join(sorted(statuses))}")

    severities = _domain(consumer, producer, "accepted_severities", "required_severities")
    if severities and "severity" in event:
        severity = str(event.get("severity") or "").strip().upper()
        if severity not in severities:
            reasons.append(f"severity {severity or '(blank)'} is not one of {','.join(sorted(severities))}")

    if source.upper() in accepted:
        expected = consumer.get("event_schema")
        schema = event.get("schema_version", event.get("schema"))
        if expected is not None and schema != expected:
            reasons.append(f"schema {schema!r} is not {expected}")

    return reasons


def scan(root: str) -> dict:
    """Classify every event file; no source filter runs before the checks.

    Returns a dict with:
      unreadable     -- contracts could not be loaded at all
      problems       -- contract-shape failures
      events_missing -- the events directory is absent (an unscanned corpus is
                        not a clean one)
      events         -- [{"name", "source", "blob_sha", "reasons"}]
      legacy         -- the pinned legacy blob set
      seen_legacy    -- legacy blobs that were actually exempted from rule 2
    """
    producer, consumer = load_contracts(root)
    if producer is None or consumer is None:
        return {"unreadable": True, "problems": [], "events_missing": False, "events": [],
                "legacy": [], "seen_legacy": []}

    validation = consumer.get("event_validation") or {}
    legacy = [str(s).lower() for s in (validation.get("legacy_relaxed_blob_shas") or [])]
    events_dir = os.path.join(root, EVENTS_PATH)
    result = {"unreadable": False, "problems": contract_problems(producer, consumer),
              "events_missing": not os.path.isdir(events_dir), "events": [],
              "legacy": legacy, "seen_legacy": []}
    if result["events_missing"]:
        return result

    for name in sorted(os.listdir(events_dir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(events_dir, name)
        record = {"name": name, "source": "", "blob_sha": "", "reasons": []}
        try:
            raw = open(path, "rb").read()
        except OSError:
            record["reasons"] = ["unreadable"]
            result["events"].append(record)
            continue
        record["blob_sha"] = git_blob_sha(raw)
        try:
            event = json.loads(raw)
        except ValueError:
            record["reasons"] = ["invalid JSON"]
            result["events"].append(record)
            continue
        if not isinstance(event, dict):
            record["reasons"] = ["invalid event shape"]
            result["events"].append(record)
            continue
        record["source"] = str(event.get("source") or "").strip()
        record["reasons"] = classify(event, record["blob_sha"], producer, consumer)
        # Track which pinned blobs were actually exempted from the required-field
        # rule, so callers can assert the exemption set is exact rather than
        # merely present.
        required = {f for f in (producer.get("required_fields") or []) if isinstance(f, str)}
        missing = required.difference(event)
        if not record["source"] and "source" not in missing:
            missing.add("source")
        if missing and record["blob_sha"] in legacy:
            result["seen_legacy"].append(record["blob_sha"])
        result["events"].append(record)
    return result
