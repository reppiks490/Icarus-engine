from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from cl_lab import watch


def run(event="push", repo=watch.CANON, branch="main", conclusion="success"):
    return {"event": event, "head_repository": {"full_name": repo}, "head_branch": branch,
            "conclusion": conclusion, "created_at": "2026-12-07T12:00:00Z",
            "html_url": f"https://github.com/{repo}/actions/runs/12", "head_sha": "a" * 40}


def test_newer_pr_cannot_mask_main_failure(monkeypatch):
    rows = [run("pull_request"), run("push", repo="someone/Icarus"), run(branch="topic"),
            run("workflow_dispatch", conclusion="failure"), run("schedule")]
    monkeypatch.setattr(watch, "_api", lambda *args: {"workflow_runs": rows})
    observed = watch.latest_main_run(watch.CANON, "gate.yml")
    assert observed["conclusion"] == "failure"
    assert observed["event"] == "workflow_dispatch"


def test_reads_next_page_before_declaring_run_unavailable(monkeypatch):
    def read(path, token):
        query = parse_qs(urlsplit(path).query)
        if query["page"] == ["1"]:
            return {"workflow_runs": [run("pull_request")] * int(query["per_page"][0])}
        assert query["page"] == ["2"]
        return {"workflow_runs": [run("schedule")]}
    monkeypatch.setattr(watch, "_api", read)
    assert watch.latest_main_run(watch.CANON, "gate.yml")["event"] == "schedule"


def test_missing_origin_cannot_supply_a_main_result(monkeypatch):
    incomplete = run()
    del incomplete["head_repository"]
    monkeypatch.setattr(watch, "_api", lambda *args: {"workflow_runs": [incomplete]})
    assert watch.latest_main_run(watch.CANON, "gate.yml") is None


def test_schedule_queries_share_the_observation_cutoff(monkeypatch):
    observed = []
    def read(path, token):
        observed.append(parse_qs(urlsplit(path).query)["created"])
        return {"total_count": 1}
    monkeypatch.setattr(watch, "_api", read)
    now = datetime(2026, 12, 8, 12, 30, 0, 500000, tzinfo=timezone.utc)
    assert watch.scheduled_runs_24h(watch.CANON, "gate.yml", now=now) == {"attempted": 1, "succeeded": 1}
    assert observed == [["2026-12-07T12:30:01Z..2026-12-08T12:30:00Z"]] * 2
