"""Offline replay of the Engine heartbeat collector using a pinned JSON transcript.

Run from the Engine root: python -m tools.replay_heartbeat_delivery FILE --sha256 DIGEST
A transcript has schema "icarus-heartbeat-transcript-v1", repository, observed_at
and requests. Each request has the collector's exact relative path, an HTTP
status, and (on HTTP 200) its decoded response body. For a commit-list response
the collector needs sha, committer.id, commit.message and commit.committer.date.
Retain the original order and every requested page. The first response must give
the main SHA observed at capture. Digests pin the input; they do not authenticate
the party that recorded it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.error import HTTPError

from cl_lab import heartbeat_delivery
from icarus_engine import timeutil

MAX_BYTES = 2 * 1024 * 1024
REPO = "reppiks490/Icarus-engine"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def replay(raw, expected_digest):
    if len(raw) > MAX_BYTES:
        raise ValueError("transcript exceeds size limit")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_digest) or digest(raw) != expected_digest:
        raise ValueError("transcript digest mismatch")
    transcript = json.loads(raw)
    if not isinstance(transcript, dict) or transcript.get("schema") != "icarus-heartbeat-transcript-v1":
        raise ValueError("unsupported transcript schema")
    if transcript.get("repository") != REPO:
        raise ValueError("transcript repository mismatch")
    cutoff = timeutil.parse_aware_utc(transcript.get("observed_at"))
    if cutoff is None:
        raise ValueError("observation time requires a UTC offset")
    requests = transcript.get("requests")
    if not isinstance(requests, list):
        raise ValueError("requests must be a list")
    cursor = 0

    def read(path, token):
        nonlocal cursor
        if cursor >= len(requests):
            raise ValueError("requested response is absent from transcript")
        response = requests[cursor]
        if not isinstance(response, dict) or response.get("path") != path:
            raise ValueError("recorded request does not match collector request")
        cursor += 1
        status = response.get("status")
        if type(status) is int and 400 <= status <= 599:
            raise HTTPError(path, status, "recorded response", None, None)
        if type(status) is not int or status != 200 or "body" not in response:
            raise ValueError("invalid recorded HTTP response")
        return response["body"]

    result = heartbeat_delivery.collect_heartbeat_delivery(read, REPO, None, now=cutoff)
    if cursor != len(requests):
        raise ValueError("transcript contains unused or mismatching requests")
    result_bytes = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {"schema": "icarus-heartbeat-replay-v1", "scope": "recorded_24h_delivery_only",
            "repository": REPO, "observed_at": cutoff.isoformat(), "input_sha256": expected_digest,
            "collector_sha256": digest(Path(heartbeat_delivery.__file__).read_bytes()),
            "time_parser_sha256": digest(Path(timeutil.__file__).read_bytes()),
            "requests_used": cursor, "status": "UNAVAILABLE" if "error" in result else "OBSERVED",
            "result_sha256": digest(result_bytes), "delivery": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--sha256", required=True, help="expected SHA-256 of the original transcript bytes")
    args = parser.parse_args()
    try:
        with args.transcript.open("rb") as handle:
            report = replay(handle.read(MAX_BYTES + 1), args.sha256)
    except (ValueError, OSError, RecursionError) as exc:
        print(f"replay unavailable: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    return 0 if report["status"] == "OBSERVED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
