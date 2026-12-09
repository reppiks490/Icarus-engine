# CL (Claude, Anthropic) — 2026-12-06 — cl_lab.watch: fail-closed federation health verdicts
"""python -m cl_lab.watch --out automation_intelligence/cl_lab/federation_health.json [--issue]

Reads current state only (never repairs, never relaxes a check):
  * latest completed run on main of the canonical gate (Icarus live-engine-federation-gate)
    and of this repo's brain-federation-contract and tests workflows;
  * peer packet age (automation_intelligence/interrepo/latest.json) vs the peer_packet
    bound in the shared policy table (CL_WATCH_PEER_PACKET_MAX_AGE_S);
  * custom-agent events missing contract.json required fields (minus exact legacy blobs);
  * successful automated delivery over 24 h, with floors derived from the canonical
    gate's remote schedule in reppiks490/Icarus@main and from the committed schedules in
    ``.github/workflows``; attempts are reported beside successes;
  * the largest gap in committed peer packet heartbeats over the same window.
With --issue it opens one "[CL] Federation health" issue when not GREEN, updates it when the
reasons change, and closes it only on a fully-evidenced GREEN (no reasons). Writes the JSON only
when the verdict or reasons change. Missing, stale, future, naive or unreadable inputs are never
reported as GREEN.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from icarus_engine.federation_watch_policy import load_policy
from icarus_engine.timeutil import parse_aware_utc

from .heartbeat_delivery import PACKET_PATH as PEER, WINDOW, collect_heartbeat_delivery
from .workflow_delivery import collect_workflow_delivery

API = "https://api.github.com"
ENGINE = "reppiks490/Icarus-engine"
CANON = "reppiks490/Icarus"
ISSUE_TITLE = "[CL] Federation health"
EVENTS = "automation_intelligence/mcp_interface/events"


def _api(path, token=None, method="GET", body=None):
    req = urllib.request.Request(API + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "icarus-cl-watch",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def latest_main_run(repo, workflow, token=None):
    # GitHub's branch filter can include PR runs from a branch named main.
    # The filtered runs API returns at most 1,000 results, newest first.
    base = f"/repos/{repo}/actions/workflows/{workflow}/runs?branch=main&status=completed&per_page=100"
    for tok in ((token, None) if token else (None,)):
        try:
            for page in range(1, 11):
                rows = _api(f"{base}&page={page}", tok)["workflow_runs"]
                if not isinstance(rows, list):
                    return None
                for r in rows:
                    if r["event"] not in ("push", "workflow_dispatch", "schedule"):
                        continue
                    origin = r["head_repository"]["full_name"]
                    if r["head_branch"] == "main" and origin.casefold() == repo.casefold():
                        return dict(conclusion=r.get("conclusion"), at=r.get("created_at"), url=r.get("html_url"),
                                    event=r["event"], sha=(r.get("head_sha") or "")[:7])
                if len(rows) < 100:
                    return None
            return None
        except (urllib.error.HTTPError, OSError, ValueError, AttributeError, KeyError, TypeError):
            continue
    return None


def _run_total(path, token):
    try:
        d = _api(path, token)
        total = d.get("total_count") if isinstance(d, dict) else None
        return total if isinstance(total, int) and not isinstance(total, bool) else None
    except (urllib.error.HTTPError, OSError, ValueError, AttributeError, TypeError):
        return None


def scheduled_runs_24h(repo, workflow, token=None, now=None):
    """Attempted and successful schedule-triggered runs in the last 24 h.

    Only the successful count may satisfy a delivery floor: queued, failed and
    cancelled runs are attempts, never delivery.
    """
    now = now or datetime.now(timezone.utc)
    # The API records creation times to whole seconds and includes both ends of a range.
    end = now.astimezone(timezone.utc).replace(microsecond=0)
    start = end - timedelta(days=1) + timedelta(seconds=1)
    window = f"{start:%Y-%m-%dT%H:%M:%SZ}..{end:%Y-%m-%dT%H:%M:%SZ}"
    base = f"/repos/{repo}/actions/workflows/{workflow}/runs?branch=main&event=schedule&created={window}&per_page=1"
    return {"attempted": _run_total(base, token),
            "succeeded": _run_total(base + "&status=success", token)}


def remote_workflow_text(repo, path, ref="main", token=None):
    """Workflow YAML text from a sibling repository, or (None, reason)."""
    try:
        d = _api(f"/repos/{repo}/contents/{path}?ref={ref}", token)
    except (urllib.error.HTTPError, OSError, ValueError, AttributeError, TypeError) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    content = d.get("content") if isinstance(d, dict) else None
    if not isinstance(content, str) or not content.strip():
        return None, "contents response carried no content"
    try:
        return base64.b64decode(content).decode("utf-8"), None
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        return None, f"contents payload is not base64 UTF-8: {exc}"


def _age_s(stamp, now):
    """Age in seconds for an unambiguous timestamp, else None (fail closed)."""
    t = parse_aware_utc(stamp)
    if t is None:
        return None
    return (now - t).total_seconds()


def packet_age(root, now):
    try:
        with open(os.path.join(root, PEER), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    for k in ("observed_at", "generated_at", "exported_at", "at_utc"):
        age = _age_s(d.get(k), now)
        if age is not None:
            return age
    return None


def malformed_events(root):
    try:
        with open(os.path.join(root, "automation_intelligence/mcp_interface/contract.json")) as f:
            producer = json.load(f)
        with open(os.path.join(root, "automation_intelligence/mcp_interface/icarus_consumer_contract.json")) as f:
            consumer = json.load(f)
    except (OSError, ValueError):
        return ["contract unreadable"]
    d = os.path.join(root, EVENTS)
    if not os.path.isdir(d):
        return ["events directory missing"]
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return ["events directory unreadable"]
    if not isinstance(producer, dict) or not isinstance(consumer, dict):
        return ["contract unreadable: expected producer and consumer objects"]

    required = producer.get("required_fields")
    sources = consumer.get("accepted_sources")
    validation = consumer.get("event_validation", {})
    if not isinstance(validation, dict):
        return ["contract unreadable: invalid event_validation"]
    legacy_shas = validation.get("legacy_relaxed_blob_shas", [])
    for key, values in (("required_fields", required), ("accepted_sources", sources),
                        ("legacy_relaxed_blob_shas", legacy_shas)):
        if (not isinstance(values, list) or
                not all(isinstance(item, str) and item.strip() for item in values)):
            return [f"contract unreadable: invalid {key}"]
    if not required or not sources:
        return ["contract unreadable: required_fields and accepted_sources must be nonempty"]
    req = set(required)
    accepted = {source.strip().upper() for source in sources}
    legacy = {sha.lower() for sha in legacy_shas}
    bad = []
    for name in names:
        if not name.endswith(".json"):
            continue
        p = os.path.join(d, name)
        try:
            with open(p, "rb") as event_file:
                raw = event_file.read()
        except OSError:
            bad.append(f"{name}: unreadable")
            continue
        blob = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
        try:
            ev = json.loads(raw)
        except ValueError:
            bad.append(f"{name}: invalid JSON")
            continue
        if not isinstance(ev, dict):
            bad.append(f"{name}: invalid event shape")
            continue
        source = ev.get("source")
        source = source.strip().upper() if isinstance(source, str) else ""
        if source and source not in accepted:
            continue
        missing = req.difference(ev)
        if not source:
            missing.add("source")
        if missing and blob not in legacy:
            bad.append(f"{name}: missing {','.join(sorted(missing))}")
    return bad


def _finite_numeric(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and (not isinstance(value, float) or math.isfinite(value)))


def _delivery_bound(key, row):
    if row.get("cadence_unknown"):
        return f"delivery {key}: scheduled cadence not derivable from {row.get('schedule_source') or 'the committed workflow'}; delivery is UNKNOWN"
    floor = row.get("delivery_floor_24h")
    if not isinstance(floor, int) or isinstance(floor, bool) or floor < 0:
        return f"delivery {key}: no delivery floor configured"
    return None


def _native_delivery(key, row, value):
    error = _delivery_bound(key, row)
    if error:
        return "unknown", error
    if not isinstance(value, dict):
        return "unknown", f"delivery {key}: attempted/successful scheduled-run counts unavailable"
    attempted, succeeded = value.get("attempted"), value.get("succeeded")
    if type(succeeded) is not int:
        observed = attempted if type(attempted) is int else "unknown"
        return "unknown", f"delivery {key}: successful scheduled-run count unavailable (attempted {observed})"
    if type(attempted) is not int or not 0 <= succeeded <= attempted:
        return "unknown", f"delivery {key}: inconsistent attempted/successful counts"
    floor = row["delivery_floor_24h"]
    if succeeded < floor:
        return "fail", f"delivery {key}: {succeeded} successful scheduled runs in 24h below floor {floor} (attempted {attempted})"
    return "ok", None


def _automatic_delivery(key, row, evidence):
    error = _delivery_bound(key, row)
    if error:
        return "unknown", error
    if not isinstance(evidence, dict) or evidence.get("error"):
        detail = evidence.get("error") if isinstance(evidence, dict) else "missing run history"
        return "unknown", f"delivery {key}: qualified workflow history unavailable ({detail})"
    scheduled, fallback = evidence.get("scheduled"), evidence.get("automatic_fallback")
    upstream = evidence.get("automated_upstream", 0)
    succeeded, gap = evidence.get("succeeded"), evidence.get("max_gap_s")
    limit = row.get("delivery_max_gap_s")
    if not (all(type(value) is int and value >= 0 for value in (scheduled, fallback, upstream, succeeded))
            and scheduled + fallback + upstream == succeeded and _finite_numeric(gap) and 0 <= gap <= WINDOW.total_seconds()
            and _finite_numeric(limit) and limit > 0):
        return "unknown", f"delivery {key}: qualified run counts or gap evidence invalid"
    floor = row["delivery_floor_24h"]
    if succeeded < floor:
        return "fail", (f"delivery {key}: {succeeded} qualified successes in 24h below floor {floor} "
                        f"({scheduled} native schedule, {fallback} automatic fallback, {upstream} upstream completion)")
    if gap > limit:
        return "fail", f"delivery {key}: largest qualified completion gap {gap:g}s exceeds {limit:g}s"
    return "ok", None


def assess_native_schedule(policy, counts):
    """Keep the original cron verdict visible even when an automatic fallback works."""
    checks = [_native_delivery(key, row, counts.get(key))
              for key, row in policy["delivery"].items() if row.get("mode") == "scheduled"]
    statuses = {status for status, _ in checks}
    verdict = "RED" if "fail" in statuses else ("UNKNOWN" if "unknown" in statuses else "GREEN")
    return verdict, [reason for _, reason in checks if reason]


def assess(state, now=None, policy=None):
    """Return (verdict, reasons); GREEN requires every input present and fresh."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if not isinstance(state, dict):
        return "UNKNOWN", ["federation state is not an object"]
    if policy is None:
        policy = load_policy(".")
    if not isinstance(policy, dict):
        return "UNKNOWN", ["federation policy is not an object"]
    components = policy.get("components")
    if not isinstance(components, dict):
        return "UNKNOWN", ["federation policy components unavailable"]
    reasons = []
    statuses = []
    for key in ("canonical_gate", "engine_event_contract", "engine_tests"):
        if key not in components:
            statuses.append("unknown")
            reasons.append(f"{key}: required policy component missing")

    for key, row in components.items():
        if not isinstance(row, dict):
            statuses.append("unknown")
            reasons.append(f"{key}: policy component is not an object")
            continue
        if key in ("canonical_gate", "engine_event_contract", "engine_tests") and row.get("mode") == "input":
            statuses.append("unknown")
            reasons.append(f"{key}: required workflow cannot be an input-only component")
            continue
        if key == "peer_packet" or row.get("mode") == "input":
            # Input rows (the peer packet) are checked by their own rule below.
            continue
        r = state.get(key)
        if not isinstance(r, dict):
            statuses.append("unknown")
            reasons.append(f"{key}: no run state (input absent)")
            continue
        conclusion = r.get("conclusion")
        if conclusion is None:
            statuses.append("unknown")
            reasons.append(f"{key}: run conclusion unavailable")
            continue
        if conclusion != "success":
            statuses.append("fail")
            reasons.append(f"{key}: {conclusion} ({r.get('at')}, {r.get('sha')})")
            continue
        age = _age_s(r.get("at"), now)
        bound = row.get("max_age_s")
        if age is None:
            statuses.append("unknown")
            reasons.append(f"{key}: last success timestamp missing, naive or unparseable")
        elif age < 0:
            statuses.append("fail")
            reasons.append(f"{key}: last success timestamp is {-age:.0f}s in the future")
        elif not _finite_numeric(bound) or bound <= 0:
            statuses.append("unknown")
            reasons.append(f"{key}: no freshness bound configured")
        elif age > bound:
            statuses.append("fail")
            reasons.append(f"{key}: last success is {age:.0f}s old (limit {bound}s)")

    peer_row = (policy.get("components") or {}).get("peer_packet")
    peer_bound = peer_row.get("max_age_s") if isinstance(peer_row, dict) else None
    age = state.get("peer_packet_age_s")
    if age is None:
        statuses.append("unknown")
        reasons.append("peer packet: missing or unreadable timestamp")
    elif not _finite_numeric(age):
        statuses.append("unknown")
        reasons.append("peer packet: non-numeric age")
    elif age < 0:
        statuses.append("fail")
        reasons.append(f"peer packet timestamp is {-age:.1f} s in the future")
    elif not _finite_numeric(peer_bound) or peer_bound <= 0:
        statuses.append("unknown")
        reasons.append("peer packet: no freshness bound configured")
    elif age > peer_bound:
        statuses.append("fail")
        reasons.append(f"peer packet age {age} s exceeds {peer_bound} s")

    bad = state.get("malformed_events")
    if bad is None:
        statuses.append("unknown")
        reasons.append("custom-agent event scan unavailable")
    elif not isinstance(bad, list):
        statuses.append("unknown")
        reasons.append("custom-agent event scan returned an unusable result")
    elif any(str(x).startswith(("contract unreadable", "events directory missing", "events directory unreadable"))
             for x in bad):
        statuses.append("unknown")
        reasons.append("custom-agent event scan input missing or unreadable")
    elif bad:
        statuses.append("fail")
        reasons.append(f"{len(bad)} malformed custom-agent event(s)")

    counts = state.get("scheduled_runs_24h")
    heartbeat = state.get("peer_heartbeat_delivery_24h")
    delivery = policy.get("delivery")
    if not isinstance(delivery, dict):
        statuses.append("unknown")
        reasons.append("delivery policy unavailable or malformed")
        delivery = {}
    for key, row in delivery.items():
        if not isinstance(row, dict):
            statuses.append("unknown")
            reasons.append(f"delivery {key}: policy row is not an object")
            continue
        if row.get("mode") == "chained":
            evidence = heartbeat if row.get("peer_packet_history") is True and isinstance(heartbeat, dict) else {}
            gap = evidence.get("max_gap_s")
            publications = evidence.get("publications")
            if not (
                not evidence.get("error")
                and _finite_numeric(gap) and 0 <= gap <= WINDOW.total_seconds()
                and type(publications) is int and publications >= 0
                and _finite_numeric(peer_bound) and peer_bound > 0
            ):
                statuses.append("unknown")
                detail = evidence.get("error") or "missing peer publication history or freshness bound"
                reasons.append(f"delivery {key}: chained peer packet delivery is UNKNOWN ({detail})")
            elif publications == 0 or gap > peer_bound:
                statuses.append("fail")
                reasons.append(f"delivery {key}: {publications} heartbeat publications in 24h; "
                               f"largest gap {gap:g}s (limit {peer_bound:g}s)")
            continue
        if row.get("automatic_fallback_title"):
            evidence = state.get("automatic_delivery_24h")
            status, reason = _automatic_delivery(key, row, evidence.get(key) if isinstance(evidence, dict) else None)
        else:
            status, reason = _native_delivery(key, row, counts.get(key) if isinstance(counts, dict) else None)
        if reason:
            statuses.append(status)
            reasons.append(reason)

    verdict = "RED" if "fail" in statuses else ("UNKNOWN" if "unknown" in statuses else "GREEN")
    return verdict, reasons


def collect(root=".", token=None, now=None):
    now = now or datetime.now(timezone.utc)
    catalogue = load_policy(root)
    remote_texts, remote_errors = {}, {}
    for key, row in (catalogue.get("delivery") or {}).items():
        remote = row.get("schedule_remote")
        if not isinstance(remote, dict):
            continue
        text, error = remote_workflow_text(remote["repo"], remote["path"],
                                          remote.get("ref", "main"), token)
        if text is None:
            remote_errors[key] = error or "remote workflow content unavailable"
        else:
            remote_texts[key] = text
    policy = load_policy(root, remote_texts=remote_texts, remote_errors=remote_errors)
    delivery = policy.get("delivery") or {}
    counts = {key: scheduled_runs_24h(row["repo"], row["workflow"], token, now=now)
              for key, row in delivery.items() if row.get("mode") != "chained"}
    automatic = {key: collect_workflow_delivery(_api, row["repo"], row["workflow"],
                                                row["automatic_fallback_title"], token, now=now,
                                                upstream_title=row.get("automated_upstream_title"))
                 for key, row in delivery.items() if row.get("automatic_fallback_title")}
    peer_delivery = delivery.get("interrepo-peer-intelligence", {})
    heartbeat = (collect_heartbeat_delivery(_api, peer_delivery["repo"], token, now=now)
                 if peer_delivery.get("peer_packet_history") is True else None)
    st = dict(checked_at=now.isoformat(), lane="CL",
              canonical_gate=latest_main_run(CANON, "live-engine-federation-gate.yml", token),
              engine_event_contract=latest_main_run(ENGINE, "brain-federation-contract.yml", token),
              engine_tests=latest_main_run(ENGINE, "tests.yml", token),
              peer_packet_age_s=packet_age(root, now), malformed_events=malformed_events(root),
              scheduled_runs_24h=counts, automatic_delivery_24h=automatic, peer_heartbeat_delivery_24h=heartbeat,
              policy=policy, execution_authorized=False)
    st["schedule_derivation"] = {
        key: {k: row.get(k) for k in ("schedule_derivation", "schedule_source",
                                      "schedule_fallback_reason", "cadence_unknown",
                                      "expected_runs_24h")}
        for key, row in (policy.get("delivery") or {}).items()
    }
    st["verdict"], st["reasons"] = assess(st, now=now, policy=policy)
    st["native_schedule_verdict"], st["native_schedule_reasons"] = assess_native_schedule(policy, counts)
    return st


def sync_issue(st, repo, token):
    issues = _api(f"/repos/{repo}/issues?state=open&per_page=100", token) or []
    mine = [i for i in issues if i.get("title") == ISSUE_TITLE and "pull_request" not in i]
    verdict = st.get("verdict")
    reasons = st.get("reasons") or []
    body = (f"Verdict: **{verdict}** (checked {st.get('checked_at')}, CL monitor)\n\n" +
            "\n".join(f"- {r}" for r in reasons) +
            "\n\nResearch-only monitor: it reports, it never relaxes a check. "
            "It closes itself only on GREEN with no reasons; UNKNOWN and partial verdicts stay open.")
    native = st.get("native_schedule_verdict")
    if native:
        body += f"\n\nNative GitHub cron: **{native}**."
        for reason in st.get("native_schedule_reasons", []):
            body += f"\n- {reason}"
    # A GREEN with reasons is not an all-clear: it means evidence was contradictory or
    # incomplete, so never let it erase the alert.
    if verdict == "GREEN" and not reasons:
        for i in mine:
            _api(f"/repos/{repo}/issues/{i['number']}/comments", token, "POST", {"body": f"Operational federation is GREEN. Native GitHub cron is {native or 'unobserved'}."})
            _api(f"/repos/{repo}/issues/{i['number']}", token, "PATCH", {"state": "closed"})
        return "closed" if mine else "none"
    if mine:
        _api(f"/repos/{repo}/issues/{mine[0]['number']}", token, "PATCH", {"body": body})
        return "updated"
    _api(f"/repos/{repo}/issues", token, "POST", {"title": ISSUE_TITLE, "body": body})
    return "opened"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="automation_intelligence/cl_lab/federation_health.json")
    ap.add_argument("--root", default=".")
    ap.add_argument("--issue", action="store_true")
    a = ap.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN")
    st = collect(a.root, token)
    prev = {}
    if os.path.exists(a.out):
        try:
            prev = json.load(open(a.out, encoding="utf-8"))
        except ValueError:
            prev = {}
    changes = ("verdict", "reasons", "native_schedule_verdict", "native_schedule_reasons")
    changed = any(prev.get(key) != st.get(key) for key in changes)
    prior = parse_aware_utc(prev.get("checked_at"))
    checked = parse_aware_utc(st["checked_at"])
    refresh = changed or prior is None or (checked - prior) >= timedelta(hours=1)
    if refresh:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(st, f, indent=1, sort_keys=True)
            f.write("\n")
    if a.issue and token and changed:
        st["issue"] = sync_issue(st, ENGINE, token)
    print(json.dumps(dict(checked_at=st["checked_at"], verdict=st["verdict"], reasons=st["reasons"],
                          native_schedule_verdict=st.get("native_schedule_verdict"),
                          automatic_delivery_24h=st.get("automatic_delivery_24h"),
                          changed=changed, refreshed=refresh, issue=st.get("issue"))))


if __name__ == "__main__":
    main()
