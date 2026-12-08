"""Measure peer delivery from the packet's committed publication history."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import urlencode

from icarus_engine.timeutil import parse_aware_utc

PACKET_PATH = "automation_intelligence/interrepo/latest.json"
WINDOW = timedelta(hours=24)
_PAGE_SIZE = 100
_MAX_PAGES = 3
_BOT_ID = 41898282  # github-actions[bot]
_SUBJECT = "federation: heartbeat Icarus peer intelligence [skip ci]"
_SHA = re.compile(r"[0-9a-f]{40}")


def _git_date(stamp: datetime) -> str:
    return stamp.isoformat(timespec="seconds").replace("+00:00", "Z")


def _publication_time(record: dict[str, Any]) -> datetime | None:
    commit = record.get("commit")
    message = commit.get("message") if isinstance(commit, dict) else None
    if not isinstance(message, str):
        raise ValueError("peer packet history is missing commit metadata")
    committer = record.get("committer")
    if not isinstance(committer, dict) or committer.get("id") != _BOT_ID:
        return None
    if message.partition("\n")[0] != _SUBJECT:
        return None
    metadata = commit.get("committer")
    stamp = parse_aware_utc(metadata.get("date") if isinstance(metadata, dict) else None)
    if stamp is None:
        raise ValueError("a peer heartbeat commit has no timestamp with a UTC offset")
    return stamp


def collect_heartbeat_delivery(
    read_api: Callable[[str, str | None], Any],
    repo: str,
    token: str | None,
    *,
    now: datetime,
) -> dict[str, Any]:
    """Report the largest gap inside a 24 h window ending at the observation time.

    A scheduled, dispatched, or event-triggered run can publish the same packet.
    Count the heartbeat commits on main and record the snapshot used to measure
    them. A partial API listing cannot establish an uninterrupted window.
    """
    if now.utcoffset() is None:
        return {"error": "peer heartbeat observation time has no UTC offset"}
    now = now.astimezone(timezone.utc)
    start = now - WINDOW
    base = f"/repos/{repo}/commits"
    try:
        head = read_api(f"{base}/main", token)
        sha = head.get("sha") if isinstance(head, dict) else None
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            return {"error": "GitHub did not return a main SHA for peer packet history"}

        query = {"sha": sha, "path": PACKET_PATH, "since": _git_date(start),
                 "until": _git_date(now), "per_page": _PAGE_SIZE}
        stamps = []
        seen = set()
        for page in range(1, _MAX_PAGES + 1):
            records = read_api(f"{base}?{urlencode({**query, 'page': page})}", token)
            if not isinstance(records, list) or len(records) > _PAGE_SIZE:
                raise ValueError("GitHub returned an invalid page of peer packet history")
            for record in records:
                revision = record.get("sha") if isinstance(record, dict) else None
                if not isinstance(revision, str) or not _SHA.fullmatch(revision) or revision in seen:
                    raise ValueError("peer packet history contains missing or duplicate commit identities")
                seen.add(revision)
                stamp = _publication_time(record)
                if stamp is not None and start <= stamp <= now:
                    stamps.append(stamp)
            if len(records) < _PAGE_SIZE:
                break
        else:
            raise ValueError("peer packet history exceeds the monitor's pagination limit")
    except HTTPError as exc:
        return {"error": f"GitHub peer packet history request failed with HTTP {exc.code}"}
    except OSError:
        return {"error": "GitHub peer packet history request failed"}
    except ValueError as exc:
        return {"error": str(exc)}

    stamps.sort()
    boundaries = [start, *stamps, now]
    return {
        "head_sha": sha,
        "observed_from": start.isoformat(),
        "observed_through": now.isoformat(),
        "publications": len(stamps),
        "last_publication_at": stamps[-1].isoformat() if stamps else None,
        "max_gap_s": max((right - left).total_seconds() for left, right in zip(boundaries, boundaries[1:])),
    }
