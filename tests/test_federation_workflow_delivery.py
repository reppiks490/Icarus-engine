"""Only actual qualified workflow deliveries can satisfy the rolling health gate."""
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from cl_lab.watch import assess, assess_native_schedule
from cl_lab.workflow_delivery import collect_workflow_delivery

NOW = datetime(2026, 12, 9, 13, tzinfo=timezone.utc)
REPO = "reppiks490/Icarus-engine"
WORKFLOW = "restored-five-durability-watchdog.yml"
TITLE = "Restored watchdog peer heartbeat fallback"


def run(id, *, minutes, event="schedule", actor=1, title=TITLE, repo=REPO, conclusion="success"):
    stamp = (NOW - timedelta(minutes=minutes)).isoformat()
    return {"id": id, "created_at": stamp, "updated_at": stamp, "event": event,
            "conclusion": conclusion, "status": "completed", "display_title": title,
            "actor": {"id": actor}, "head_branch": "main", "head_repository": {"full_name": repo}}


def collect(scheduled, dispatched, upstream=None):
    def read(path, token):
        query = parse_qs(urlsplit(path).query)
        assert token == "test-token"
        assert query["branch"] == ["main"]
        assert "status" not in query
        assert query["created"] == ["2026-12-08T13:00:01Z..2026-12-09T13:00:00Z"]
        page = int(query["page"][0])
        size = int(query["per_page"][0])
        histories = {"schedule": scheduled, "workflow_dispatch": dispatched, "workflow_run": upstream or []}
        rows = histories[query["event"][0]]
        return {"total_count": len(rows), "workflow_runs": rows[(page - 1) * size:page * size]}
    options = {"upstream_title": "Restored watchdog"} if upstream is not None else {}
    return collect_workflow_delivery(read, REPO, WORKFLOW, TITLE, "test-token", now=NOW, **options)


def test_qualified_history_spans_pages_and_direct_manual_runs_cannot_fill_it():
    good = [run(n, minutes=n * 9, event="workflow_dispatch", actor=41898282) for n in range(1, 160)]
    unqualified = [run(201, minutes=1, event="workflow_dispatch"),
                   run(202, minutes=2, event="workflow_dispatch", actor=41898282, title="different workflow input"),
                   run(203, minutes=3, event="workflow_dispatch", actor=41898282, repo="fork/Engine")]
    result = collect([run(200, minutes=3)], good + unqualified)
    assert result["scheduled"] == 1
    assert result["automatic_fallback"] == 159
    assert result["succeeded"] == 160
    assert result["max_gap_s"] == 540
    assert result["latest_run_id"] == 200


def test_only_the_named_workflow_completion_supplies_upstream_delivery():
    auto = {**run(901, minutes=2, event="workflow_run", title="Restored watchdog"),
            "path": ".github/workflows/restored-five-durability-watchdog.yml"}
    different_file = {**auto, "id": 902, "path": ".github/workflows/other.yml"}
    different_title = {**auto, "id": 903, "display_title": "Other workflow"}
    state = collect([], [run(904, minutes=1, event="workflow_dispatch", title="Restored watchdog")],
                    [different_file, auto, different_title])
    assert state["automated_upstream"] == state["succeeded"] == 1
    assert state["scheduled"] == state["automatic_fallback"] == 0
    assert state["latest_run_id"] == 901


def test_full_history_qualifies_only_completed_successes():
    successful = run(910, minutes=4, event="workflow_dispatch", actor=41898282)
    failed = {**successful, "id": 911, "conclusion": "failure"}
    pending = {**successful, "id": 912, "status": "in_progress", "conclusion": None}
    cancelled = run(913, minutes=1, conclusion="cancelled")
    result = collect([cancelled], [pending, failed, successful])
    assert result["scheduled"] == 0
    assert result["automatic_fallback"] == result["succeeded"] == 1
    assert result["latest_run_id"] == 910


def test_incomplete_or_duplicate_api_history_does_not_pass():
    assert "error" in collect([run(1, minutes=2), run(1, minutes=3)], [])
    assert "error" in collect_workflow_delivery(lambda *_: {"total_count": 1, "workflow_runs": []},
                                                REPO, WORKFLOW, TITLE, None, now=NOW)

    def unavailable(path, _token):
        raise HTTPError(path, 503, "temporarily unavailable", {}, None)
    assert "503" in collect_workflow_delivery(unavailable, REPO, WORKFLOW, TITLE, None, now=NOW)["error"]


def test_native_cron_and_delivered_work_have_independent_verdicts():
    keys = ("canonical_gate", "engine_event_contract", "engine_tests")
    ok = {"conclusion": "success", "at": NOW.isoformat()}
    policy = {"components": {**{key: {"max_age_s": 3600} for key in keys}, "peer_packet": {"max_age_s": 1800}},
              "delivery": {"watchdog": {"mode": "scheduled", "automatic_fallback_title": TITLE,
                                        "delivery_floor_24h": 144, "delivery_max_gap_s": 1800}}}
    native = {"watchdog": {"attempted": 4, "succeeded": 4}}
    effect = {"scheduled": 4, "automatic_fallback": 100, "automated_upstream": 40, "succeeded": 144, "max_gap_s": 900}
    state = {**dict.fromkeys(keys, ok), "peer_packet_age_s": 10, "malformed_events": [],
             "scheduled_runs_24h": native, "automatic_delivery_24h": {"watchdog": effect}}
    assert assess(state, now=NOW, policy=policy) == ("GREEN", [])
    assert assess_native_schedule(policy, native)[0] == "RED"
    assert assess({**state, "automatic_delivery_24h": {}}, now=NOW, policy=policy)[0] == "UNKNOWN"
    assert assess({**state, "automatic_delivery_24h": {"watchdog": {**effect, "max_gap_s": 1801}}},
                  now=NOW, policy=policy)[0] == "RED"
    assert assess({**state, "automatic_delivery_24h": {"watchdog": {**effect, "automatic_fallback": 99, "succeeded": 143}}},
                  now=NOW, policy=policy)[0] == "RED"
