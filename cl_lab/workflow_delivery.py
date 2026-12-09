"""Prove completed workflow delivery from native schedule and trusted fallback runs."""
from datetime import timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode

from icarus_engine.timeutil import parse_aware_utc

from .heartbeat_delivery import WINDOW

BOT_ID = 41898282
PAGE_SIZE = 100
API_LIMIT = 1000


def _workflow_runs(read_api, path, token, event, start, end):
    boundaries = f"{start + timedelta(seconds=1):%Y-%m-%dT%H:%M:%SZ}..{end:%Y-%m-%dT%H:%M:%SZ}"
    # GitHub's status-filtered history can omit runs that appear in the full listing.
    query = {"branch": "main", "event": event, "created": boundaries, "per_page": PAGE_SIZE}
    seen = set()
    expected_total = None
    for page in range(1, API_LIMIT // PAGE_SIZE + 1):
        payload = read_api(f"{path}?{urlencode({**query, 'page': page})}", token)
        rows, total = payload["workflow_runs"], payload["total_count"]
        if type(total) is not int or not 0 <= total <= API_LIMIT or not isinstance(rows, list):
            raise ValueError("workflow history has invalid pagination metadata")
        if expected_total is None:
            expected_total = total
        if total != expected_total or len(rows) != min(PAGE_SIZE, max(0, total - (page - 1) * PAGE_SIZE)):
            raise ValueError("workflow history changed or is incomplete during pagination")
        for row in rows:
            run_id = row["id"]
            if type(run_id) is not int or run_id <= 0 or run_id in seen:
                raise ValueError("workflow history contains missing or duplicate run identities")
            seen.add(run_id)
            yield row
        if len(seen) == total:
            return
    raise ValueError("workflow history exceeds the monitor's pagination limit")


def collect_workflow_delivery(read_api, repo, workflow, fallback_title, token, *, now, upstream_title=None):
    """Count real main successes and bound the largest gap in the full rolling window."""
    if now.utcoffset() is None:
        return {"error": "workflow observation time has no UTC offset"}
    end = now.astimezone(timezone.utc).replace(microsecond=0)
    start = end - WINDOW
    path = f"/repos/{repo}/actions/workflows/{workflow}/runs"
    events = {"schedule": "scheduled", "workflow_dispatch": "automatic_fallback"}
    if upstream_title:
        events["workflow_run"] = "automated_upstream"
    counts = dict.fromkeys(events.values(), 0)
    deliveries = []
    credited = set()
    try:
        for event, kind in events.items():
            for run in _workflow_runs(read_api, path, token, event, start, end):
                origin = (run.get("head_repository") or {}).get("full_name")
                if run["head_branch"] != "main" or not isinstance(origin, str) or origin.casefold() != repo.casefold():
                    continue
                if run["event"] != event:
                    raise ValueError("workflow response did not match its delivery filters")
                if run["status"] != "completed" or run["conclusion"] != "success":
                    continue
                if event == "workflow_dispatch" and (
                    run.get("display_title") != fallback_title or (run.get("actor") or {}).get("id") != BOT_ID
                ):
                    continue
                if event == "workflow_run" and (
                    run.get("path") != f".github/workflows/{workflow}" or run.get("display_title") != upstream_title
                ):
                    continue
                created = parse_aware_utc(run.get("created_at"))
                completed = parse_aware_utc(run.get("updated_at"))
                if created is None or completed is None or not (start < created <= end and created <= completed):
                    raise ValueError("workflow history contains an invalid run timestamp")
                if completed > end:
                    continue  # The run finished after this observation was anchored.
                if run["id"] in credited:
                    raise ValueError("one workflow run cannot supply two deliveries")
                credited.add(run["id"])
                counts[kind] += 1
                deliveries.append((completed, run["id"]))
    except HTTPError as exc:
        return {"error": f"GitHub workflow history request failed with HTTP {exc.code}"}
    except OSError:
        return {"error": "GitHub workflow history request failed"}
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        return {"error": str(exc)}

    deliveries.sort()
    boundaries = [start, *(stamp for stamp, _ in deliveries), end]
    return {**counts, "succeeded": len(deliveries),
            "observed_from": start.isoformat(), "observed_through": end.isoformat(),
            "latest_run_id": deliveries[-1][1] if deliveries else None,
            "max_gap_s": max((right - left).total_seconds() for left, right in zip(boundaries, boundaries[1:]))}
