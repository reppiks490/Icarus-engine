"""Validate every MCP event before deciding whether its source is ingested.

Builds on Engine PR #307's shared-scanner design. Producer-required fields apply
to all sources when ``strict_v1_required_fields`` is true (the default), and to
accepted sources when it is false. Source attribution and declared value rules
remain universal. Only exact legacy Git blobs may omit required envelope keys;
that exemption never excuses missing attribution or execution authority.

Schema identity remains a consumer-ingest rule for accepted sources. Optional
status/severity domains are enforced only when a contract declares them. This
module does not infer a contract for receipts/ or research_runs/.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re

PRODUCER_PATH = "automation_intelligence/mcp_interface/contract.json"
CONSUMER_PATH = "automation_intelligence/mcp_interface/icarus_consumer_contract.json"
EVENTS_PATH = "automation_intelligence/mcp_interface/events"
_BLOB_SHA = re.compile(r"[0-9a-fA-F]{40}")


def git_blob_sha(raw: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON key")
        value[key] = item
    return value


def _finite_float(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("nonfinite JSON number")
    return value


def _invalid_constant(raw):
    raise ValueError("nonfinite JSON constant")


def _read_json(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    return raw, _decode_json(raw)


def _decode_json(raw):
    return json.loads(raw, object_pairs_hook=_unique_object,
                      parse_float=_finite_float, parse_constant=_invalid_constant)


def load_contracts(root) -> tuple[dict | None, dict | None]:
    """Return both contract objects; unreadable or ambiguous JSON is unavailable."""
    documents = []
    for relative in (PRODUCER_PATH, CONSUMER_PATH):
        try:
            _, document = _read_json(os.path.join(root, relative))
            documents.append(document if isinstance(document, dict) else None)
        except (OSError, ValueError, RecursionError):
            documents.append(None)
    return documents[0], documents[1]


def _valid_strings(values, *, empty=False):
    return (isinstance(values, list) and (bool(values) or empty)
            and all(isinstance(value, str) and value.strip() for value in values))


def contract_problems(producer, consumer) -> list[str]:
    """Report malformed declarations before they can disable or crash the scan."""
    if not isinstance(producer, dict) or not isinstance(consumer, dict):
        return ["expected producer and consumer objects"]
    problems = []
    for role, document, key in (("producer", producer, "required_fields"),
                                ("consumer", consumer, "accepted_sources")):
        if not _valid_strings(document.get(key)):
            problems.append(f"{role}: invalid {key}")
    for role, document, keys in (
        ("producer", producer, ("required_categories", "required_statuses", "required_severities")),
        ("consumer", consumer, ("accepted_categories", "accepted_statuses", "accepted_severities")),
    ):
        for key in keys:
            if key in document and not _valid_strings(document[key]):
                problems.append(f"{role}: invalid {key}")
    if "event_schema" in consumer:
        schema = consumer["event_schema"]
        if not isinstance(schema, str) or not schema.strip():
            problems.append("consumer: invalid event_schema")
    validation = consumer.get("event_validation", {})
    if not isinstance(validation, dict):
        problems.append("consumer: invalid event_validation")
        return problems
    if ("strict_v1_required_fields" in validation
            and type(validation["strict_v1_required_fields"]) is not bool):
        problems.append("consumer: invalid strict_v1_required_fields")
    legacy = validation.get("legacy_relaxed_blob_shas", [])
    if (not _valid_strings(legacy, empty=True)
            or any(not _BLOB_SHA.fullmatch(value) for value in legacy)):
        problems.append("consumer: invalid legacy_relaxed_blob_shas")
    return problems


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _domain(producer, consumer, key):
    values = consumer.get("accepted_" + key, producer.get("required_" + key, []))
    return {value.strip().upper() for value in values}


def classify(event, blob_sha: str, producer, consumer) -> list[str]:
    """Return findings without trusting the event's source or coercing its type."""
    problems = contract_problems(producer, consumer)
    if problems:
        return ["contract unreadable: " + problem for problem in problems]
    if not isinstance(event, dict):
        return ["invalid event shape"]

    validation = consumer.get("event_validation", {})
    strict = validation.get("strict_v1_required_fields", True)
    legacy = {value.lower() for value in validation.get("legacy_relaxed_blob_shas", [])}
    accepted = {value.strip().upper() for value in consumer["accepted_sources"]}
    source = _text(event.get("source"))
    required = set(producer["required_fields"])
    missing = required.difference(event) if strict or source.upper() in accepted else set()
    if blob_sha.lower() in legacy:
        missing.clear()
    if not source:
        missing.add("source")
    reasons = ["missing " + ",".join(sorted(missing))] if missing else []

    if (("execution_authorized" in event or "execution_authorized" in required)
            and event.get("execution_authorized") is not False):
        reasons.append(f"execution_authorized is not false ({event.get('execution_authorized')!r})")
    for key, plural in (("category", "categories"), ("status", "statuses"),
                        ("severity", "severities")):
        domain = _domain(producer, consumer, plural)
        if domain and key in event:
            value = _text(event[key]).upper()
            if value not in domain:
                reasons.append(f"{key} {value or '(blank)'} is not one of {','.join(sorted(domain))}")
    if source.upper() in accepted and "event_schema" in consumer:
        expected = consumer["event_schema"]
        schema = event.get("schema_version", event.get("schema"))
        if schema != expected:
            reasons.append(f"schema {schema!r} is not {expected}")
    return reasons


def scan(root) -> dict:
    """Classify every JSON event and preserve missing/unreadable-input evidence.

    ``seen_legacy`` contains only exact blobs whose omitted declared keys were
    exempted. Callers can require this set to equal the unchanged legacy list.
    Unreadable contracts or directories never produce a clean empty result.
    """
    result = {"unreadable": False, "problems": [], "events_missing": False,
              "events": [], "legacy": [], "seen_legacy": []}
    producer, consumer = load_contracts(root)
    if producer is None or consumer is None:
        result["unreadable"] = True
        return result
    events_dir = os.path.join(root, EVENTS_PATH)
    if not os.path.isdir(events_dir):
        result["events_missing"] = True
        return result
    try:
        names = sorted(os.listdir(events_dir))
    except OSError:
        result["problems"] = ["events directory unreadable"]
        return result
    problems = contract_problems(producer, consumer)
    if problems:
        result["problems"] = ["contract unreadable: " + problem for problem in problems]
        return result

    validation = consumer.get("event_validation", {})
    legacy = [value.lower() for value in validation.get("legacy_relaxed_blob_shas", [])]
    result["legacy"] = legacy
    strict = validation.get("strict_v1_required_fields", True)
    accepted = {value.strip().upper() for value in consumer["accepted_sources"]}
    required = set(producer["required_fields"])
    for name in names:
        if not name.endswith(".json"):
            continue
        record = {"name": name, "source": "", "blob_sha": "", "reasons": []}
        result["events"].append(record)
        try:
            with open(os.path.join(events_dir, name), "rb") as handle:
                raw = handle.read()
        except OSError:
            record["reasons"] = ["unreadable"]
            continue
        record["blob_sha"] = git_blob_sha(raw)
        try:
            event = _decode_json(raw)
        except (ValueError, RecursionError):
            record["reasons"] = ["invalid JSON"]
            continue
        if isinstance(event, dict):
            record["source"] = _text(event.get("source"))
        record["reasons"] = classify(event, record["blob_sha"], producer, consumer)
        if (isinstance(event, dict) and required.difference(event)
                and (strict or record["source"].upper() in accepted)
                and record["blob_sha"] in legacy):
            result["seen_legacy"].append(record["blob_sha"])
    return result
