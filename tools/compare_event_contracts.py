"""Compare Engine event envelopes from a local Git repository, without checking out revisions.

python -m tools.compare_event_contracts --before SHA --after SHA --corpus SHA event.json
All three pins must be full local SHA-1 commit IDs. Each contract pin selects both
published contract files. Only the explicitly named corpus files are inspected.
The report covers producer-required keys and categories, attribution, and the
consumer's source, category, schema and observation-only gates.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

INTERFACE = "automation_intelligence/mcp_interface"
MAX_BYTES = 1024 * 1024
MAX_FILES = 512
SHA = re.compile(r"[0-9a-f]{40}")


class Unavailable(ValueError):
    """The selected evidence could not be evaluated."""


def git(repo, *args):
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), "cat-file", *args],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, "GIT_ALLOW_PROTOCOL": "", "GIT_NO_LAZY_FETCH": "1"},
        check=False,
    )
    if result.returncode:
        raise Unavailable("OBJECT_UNAVAILABLE")
    return result.stdout


def read_blob(repo, pin, path):
    obj = f"{pin}:{path}"
    if git(repo, "-t", obj).strip() != b"blob":
        raise Unavailable("OBJECT_NOT_BLOB")
    if int(git(repo, "-s", obj)) > MAX_BYTES:
        raise Unavailable("BLOB_SIZE_LIMIT")
    raw = git(repo, "blob", obj)
    blob = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
    return raw, blob


def strings(document, key, *, empty=False):
    values = document.get(key)
    if (not isinstance(values, list) or not (values or empty)
            or not all(isinstance(item, str) and item.strip() for item in values)):
        raise Unavailable("INVALID_CONTRACT_FIELD:" + key)
    return set(values)


def contracts(repo, pin):
    ids, docs = {}, {}
    try:
        for role, name in (("producer", "contract.json"), ("consumer", "icarus_consumer_contract.json")):
            raw, ids[role] = read_blob(repo, pin, f"{INTERFACE}/{name}")
            docs[role] = json.loads(raw)
            if not isinstance(docs[role], dict):
                raise Unavailable("CONTRACT_NOT_OBJECT:" + role)
        prod, cons = docs["producer"], docs["consumer"]
        validation = cons.get("event_validation")
        if not isinstance(validation, dict):
            raise Unavailable("INVALID_CONTRACT_FIELD:event_validation")
        legacy = strings(validation, "legacy_relaxed_blob_shas", empty=True)
        if any(not SHA.fullmatch(blob) for blob in legacy):
            raise Unavailable("INVALID_CONTRACT_FIELD:legacy_relaxed_blob_shas")
        schema = cons.get("event_schema")
        if not isinstance(schema, str) or not schema.strip():
            raise Unavailable("INVALID_CONTRACT_FIELD:event_schema")
        rules = {"required": strings(prod, "required_fields"),
                 "producer_categories": strings(prod, "required_categories"),
                 "sources": strings(cons, "accepted_sources"),
                 "consumer_categories": strings(cons, "accepted_categories"),
                 "schema": schema, "legacy": legacy}
        error = None
    except Unavailable as err:
        rules, error = None, str(err)
    except (ValueError, UnicodeError, RecursionError):
        rules, error = None, "INVALID_CONTRACT_JSON"
    return rules, {"commit": pin, "blobs": ids, "unavailable": error}


def normalized(value):
    return value.strip().upper() if isinstance(value, str) else ""


def evaluate(event, blob, rules):
    source = normalized(event.get("source"))
    category = normalized(event.get("category"))
    missing = sorted(rules["required"].difference(event))
    exemption = bool(missing and blob in rules["legacy"])
    structural = []
    if not exemption:
        structural.extend("MISSING_FIELD:" + key for key in missing)
    if "category" in event and category not in rules["producer_categories"]:
        structural.append("PRODUCER_CATEGORY")
    ingest = []
    if source not in rules["sources"]:
        ingest.append("SOURCE_UNLISTED" if source else "SOURCE_MISSING")
    if category not in rules["consumer_categories"]:
        ingest.append("CONSUMER_CATEGORY")
    if event.get("schema_version", event.get("schema")) != rules["schema"]:
        ingest.append("CONSUMER_SCHEMA")
    if event.get("execution_authorized") is not False:
        ingest.append("OBSERVATION_ONLY_REQUIRED")
    return {"structural_findings": structural, "attribution": "present" if source else "missing",
            "consumer_findings": ingest, "eligible": not (ingest or structural),
            "exempt_missing_fields": missing if exemption else []}


def compare(repo, before, after, corpus, names):
    if not names or len(names) > MAX_FILES or len(set(names)) != len(names):
        raise ValueError(f"select 1 to {MAX_FILES} distinct event filenames")
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+\.json", name) for name in names):
        raise ValueError("event names must be individual JSON filenames")
    for pin in (before, after, corpus):
        if not SHA.fullmatch(pin) or git(repo, "-t", pin).strip() != b"commit":
            raise ValueError("each pin must identify a local full SHA-1 commit")
    old, before_meta = contracts(repo, before)
    new, after_meta = contracts(repo, after)
    rows = []
    counts = {"changed": 0, "unchanged": 0, "unavailable": 0}
    for name in sorted(names):
        row = {"name": name, "blob": None, "before": None, "after": None, "input_error": None}
        try:
            raw, row["blob"] = read_blob(repo, corpus, f"{INTERFACE}/events/{name}")
            event = json.loads(raw)
            if not isinstance(event, dict):
                raise Unavailable("EVENT_NOT_OBJECT")
            if old is not None:
                row["before"] = evaluate(event, row["blob"], old)
            if new is not None:
                row["after"] = evaluate(event, row["blob"], new)
        except Unavailable as err:
            row["input_error"] = str(err)
        except (ValueError, UnicodeError, RecursionError):
            row["input_error"] = "INVALID_EVENT_JSON"
        status = "unavailable"
        if row["before"] is not None and row["after"] is not None:
            status = "changed" if row["before"] != row["after"] else "unchanged"
        row["comparison"] = status
        counts[status] += 1
        rows.append(row)
    return {"schema": "icarus-event-envelope-comparison-v1", "before": before_meta,
            "after": after_meta, "corpus_commit": corpus, "selected": len(rows),
            "counts": counts, "events": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("."))
    for flag in ("before", "after", "corpus"):
        parser.add_argument("--" + flag, required=True)
    parser.add_argument("events", nargs="+")
    args = parser.parse_args()
    try:
        report = compare(args.repo, args.before, args.after, args.corpus, args.events)
    except (OSError, ValueError) as err:
        parser.exit(2, f"event comparison unavailable: {err}\n")
    print(json.dumps(report, sort_keys=True, indent=2))
    return 2 if report["counts"]["unavailable"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
