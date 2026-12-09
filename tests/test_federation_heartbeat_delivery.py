from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from cl_lab import watch
from cl_lab.heartbeat_delivery import PACKET_PATH, collect_heartbeat_delivery

NOW = datetime(2026, 12, 8, 6, tzinfo=timezone.utc)
START = NOW - timedelta(hours=24)
HEAD = "a" * 40
HEARTBEAT = "federation: heartbeat Icarus peer intelligence [skip ci]"


def _commit(number, stamp, *, bot=True, message=HEARTBEAT):
    return {
        "sha": f"{number:040x}",
        "committer": {"id": 41898282 if bot else 1},
        "commit": {"message": message, "committer": {"date": stamp.isoformat()}},
    }


def _history(pages):
    def read_api(path, token):
        assert token == "fixture"
        if path == f"/repos/{watch.ENGINE}/commits/main":
            return {"sha": HEAD}
        url = urlsplit(path)
        assert url.path == f"/repos/{watch.ENGINE}/commits"
        query = parse_qs(url.query)
        assert query["sha"] == [HEAD]
        assert query["path"] == [PACKET_PATH]
        assert query["since"] == ["2026-12-07T06:00:00Z"]
        assert query["until"] == ["2026-12-08T06:00:00Z"]
        assert query["per_page"] == ["100"]
        return pages[int(query["page"][0]) - 1]
    return read_api


def _collect(pages):
    return collect_heartbeat_delivery(_history(pages), watch.ENGINE, "fixture", now=NOW)


def _series(*, skip=()):
    return [_commit(index, START + timedelta(minutes=index * 20))
            for index in range(1, 73) if index not in skip]


@pytest.mark.parametrize(("skipped", "age", "verdict", "gap"), [
    ((), 5, "GREEN", 1200),
    ((20,), 5, "RED", 2400),
    (range(1, 73), 5, "RED", 86400),
    ((), 1801, "RED", 1200),
])
def test_monitor_checks_publication_history_and_latest_packet_age(
    tmp_path, monkeypatch, skipped, age, verdict, gap,
):
    scheduled = []
    history = _history([list(reversed(_series(skip=skipped)))])

    def api(path, token):
        if "/commits" in path:
            return history(path, token)
        if "/contents/" in path:
            return {"content": base64.b64encode(b'on:\n  schedule:\n    - cron: "0 0 * * *"\n').decode()}
        url = urlsplit(path)
        query = parse_qs(url.query)
        repo = url.path.split("/actions/workflows/")[0].removeprefix("/repos/")
        assert repo in (watch.CANON, watch.ENGINE)
        if query.get("event") == ["schedule"]:
            count, interval = (2, 480) if repo == watch.CANON else (144, 10)
            if query["per_page"] == ["1"]:
                scheduled.append(path)
                return {"total_count": count}
            first = (int(query["page"][0]) - 1) * 100
            rows = []
            for index in range(first + 1, min(first + 100, count) + 1):
                stamp = (START + timedelta(minutes=index * interval)).isoformat()
                rows.append({"id": index, "event": "schedule", "status": "completed", "conclusion": "success",
                             "created_at": stamp, "updated_at": stamp, "head_branch": "main",
                             "head_repository": {"full_name": repo}})
            return {"total_count": count, "workflow_runs": rows}
        if query.get("event") in (["workflow_dispatch"], ["workflow_run"]):
            return {"total_count": 0, "workflow_runs": []}
        return {"workflow_runs": [{
            "event": "push",
            "head_branch": "main",
            "head_repository": {"full_name": repo},
            "conclusion": "success",
            "created_at": NOW.isoformat(),
        }]}

    watchdog = tmp_path / ".github/workflows/restored-five-durability-watchdog.yml"
    watchdog.parent.mkdir(parents=True)
    watchdog.write_text('on:\n  schedule:\n    - cron: "*/5 * * * *"\n', encoding="utf-8")
    monkeypatch.setattr(watch, "_api", api)
    monkeypatch.setattr(watch, "packet_age", lambda *args: age)
    monkeypatch.setattr(watch, "malformed_events", lambda *args: [])
    state = watch.collect(str(tmp_path), token="fixture", now=NOW)
    assert state["verdict"] == verdict, state["reasons"]
    assert state["peer_heartbeat_delivery_24h"]["max_gap_s"] == gap
    assert state["peer_heartbeat_delivery_24h"]["publications"] == 72 - len(skipped)
    assert state["peer_heartbeat_delivery_24h"]["head_sha"] == HEAD
    assert len(scheduled) == 4
    assert all("branch=main" in path and "interrepo-peer-intelligence" not in path for path in scheduled)
    if skipped:
        assert any(f"largest gap {gap}s (limit 1800s)" in reason for reason in state["reasons"])
    if age > 1800:
        assert any(reason.startswith("peer packet age") for reason in state["reasons"])


def test_history_pages_are_pinned_and_other_edits_do_not_count():
    other_edits = [_commit(n, NOW, message="refresh documentation") for n in range(500, 598)]
    other_edits += [_commit(600, NOW, bot=False), _commit(601, NOW + timedelta(seconds=1))]
    evidence = _collect([other_edits, [_commit(602, START + timedelta(seconds=30))]])
    assert evidence["publications"] == 1
    assert evidence["max_gap_s"] == 86370
    assert evidence["last_publication_at"] == "2026-12-07T06:00:30+00:00"


def test_empty_history_is_observed_evidence():
    publication = _collect([[]])
    assert publication["max_gap_s"] == 86400
    assert publication["publications"] == 0
    assert publication["last_publication_at"] is None


def test_history_fetch_failure_is_explicit():
    def unavailable(path, token):
        raise HTTPError(path, 503, "unavailable", {}, None)

    evidence = collect_heartbeat_delivery(unavailable, watch.ENGINE, "fixture", now=NOW)
    assert evidence == {"error": "GitHub peer packet history request failed with HTTP 503"}


def test_a_repeated_page_cannot_count_as_full_history():
    page = [_commit(n, NOW) for n in range(1, 101)]
    assert "duplicate commit" in _collect([page, page])["error"]


def test_naive_heartbeat_time_cannot_establish_delivery():
    record = _commit(1, NOW.replace(tzinfo=None))
    assert "no timestamp with a UTC offset" in _collect([[record]])["error"]
