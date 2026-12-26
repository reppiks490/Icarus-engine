from pathlib import Path

from icarus_engine.federation_watch_policy import (
    cron_runs_per_day,
    crons_from_text,
    load_policy,
    scheduled_runs_per_day,
    workflow_crons,
)

ROOT = Path(__file__).parents[1]


def test_committed_cron_entries_are_expanded():
    assert cron_runs_per_day("17 0,6,12,18 * * *") == 4
    assert cron_runs_per_day("2-52/10 * * * *") == 144
    assert cron_runs_per_day("*/15 * * * *") == 96
    # A weekday restriction is not a daily cadence; callers mark it UNKNOWN
    # rather than comparing a weekly schedule to a daily floor.
    assert cron_runs_per_day("0 9 * * 1-5") is None
    assert cron_runs_per_day("not a cron") is None


def test_policy_derives_floors_from_the_committed_workflows():
    policy = load_policy(ROOT)
    watchdog = policy["delivery"]["restored-five-durability-watchdog"]
    assert watchdog["expected_runs_24h"] == 288
    assert watchdog["delivery_floor_24h"] == 144
    assert watchdog["cadence_unknown"] is False
    assert "committed" not in watchdog["source"]  # source is the derived schedule text
    assert "288" in watchdog["source"]
    interrepo = policy["delivery"]["interrepo-peer-intelligence"]
    assert interrepo["mode"] == "chained"
    assert interrepo["delivery_floor_24h"] is None
    assert "workflow_dispatch" in interrepo["source"]


def test_policy_documents_defaults_where_schedule_is_not_committed_here():
    policy = load_policy(ROOT)
    canonical = policy["components"]["canonical_gate"]
    assert canonical["max_age_s"] == 26 * 60 * 60
    delivery = policy["delivery"]["canonical_gate"]
    assert delivery["delivery_floor_24h"] == 2
    assert delivery["schedule_derivation"] == "default-fallback"
    assert delivery["schedule_fallback_reason"]
    assert policy["components"]["peer_packet"]["max_age_s"] == 1800
    assert policy["components"]["peer_packet"]["env_max_age"] == "CL_WATCH_PEER_PACKET_MAX_AGE_S"
    assert policy["components"]["engine_event_contract"]["max_age_s"] == 45 * 24 * 60 * 60
    assert policy["components"]["engine_tests"]["max_age_s"] == 45 * 24 * 60 * 60


def test_policy_env_overrides_are_applied():
    policy = load_policy(ROOT, env={
        "CL_WATCH_CANONICAL_GATE_MAX_AGE_S": "60",
        "CL_WATCH_PEER_PACKET_MAX_AGE_S": "120",
        "CL_WATCH_RESTORED_FIVE_DURABILITY_WATCHDOG_DELIVERY_FLOOR": "7",
    })
    assert policy["components"]["canonical_gate"]["max_age_s"] == 60
    assert policy["components"]["peer_packet"]["max_age_s"] == 120
    assert policy["delivery"]["restored-five-durability-watchdog"]["delivery_floor_24h"] == 7
    assert policy["components"]["canonical_gate"]["env_max_age"] == "CL_WATCH_CANONICAL_GATE_MAX_AGE_S"


def test_canonical_gate_remote_schedule_is_parsed_and_floored_on_runs():
    remote = 'on:\n  schedule:\n    - cron: "0 */6 * * *"\n'
    policy = load_policy(ROOT, remote_texts={"canonical_gate": remote})
    row = policy["delivery"]["canonical_gate"]
    assert row["schedule_derivation"] == "remote"
    assert row["schedule_fallback_reason"] is None
    assert row["expected_runs_24h"] == 4
    assert row["delivery_floor_24h"] == 2
    assert "reppiks490/Icarus@main" in row["source"]


def test_remote_read_failure_is_recorded_and_keeps_the_documented_default():
    policy = load_policy(ROOT, remote_errors={"canonical_gate": "HTTPError: 503"})
    row = policy["delivery"]["canonical_gate"]
    assert row["schedule_derivation"] == "default-fallback"
    assert "HTTPError: 503" in row["schedule_fallback_reason"]
    assert row["delivery_floor_24h"] == 2


def test_weekly_cron_marks_delivery_unknown_not_ungated(tmp_path):
    workflow = tmp_path / ".github/workflows/restored-five-durability-watchdog.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text('on:\n  schedule:\n    - cron: "0 3 * * 1"\n')
    policy = load_policy(tmp_path)
    row = policy["delivery"]["restored-five-durability-watchdog"]
    assert row["cadence_unknown"] is True
    assert row["delivery_floor_24h"] is None
    assert "UNKNOWN" in row["source"]


def test_live_icarus_schedule_block_derives_four_runs_and_floor_two():
    # Verbatim `schedule:` block read live from
    # reppiks490/Icarus@main:.github/workflows/live-engine-federation-gate.yml
    # on 2026-12-06. Keep it byte-identical to what the live read returned.
    block = (Path(__file__).parent / "fixtures/live_engine_federation_gate_schedule.txt").read_text(
        encoding="utf-8")
    assert crons_from_text(block) == ["17 */6 * * *"]
    assert cron_runs_per_day("17 */6 * * *") == 4

    policy = load_policy(ROOT, remote_texts={"canonical_gate": block})
    row = policy["delivery"]["canonical_gate"]
    assert row["schedule_derivation"] == "remote"
    assert row["schedule_fallback_reason"] is None
    assert row["cadence_unknown"] is False
    assert row["expected_runs_24h"] == 4
    assert row["delivery_floor_24h"] == 2
    assert "reppiks490/Icarus@main" in row["source"]


def test_watchdog_triggers_cover_every_five_minute_slot_once_in_each_half_day():
    times = []
    for expression in workflow_crons(ROOT / ".github/workflows/restored-five-durability-watchdog.yml"):
        minute, hours, *calendar = expression.split()
        assert calendar == ["*", "*", "*"]
        assert minute.isdigit(), "each native trigger must own one minute offset"
        morning, evening = map(int, hours.split(","))
        assert evening - morning == 12
        times.extend(((morning, int(minute)), (evening, int(minute))))
    expected = [(hour, minute) for hour in range(24) for minute in range(2, 60, 5)]
    assert sorted(times) == expected
    assert scheduled_runs_per_day(ROOT, "restored-five-durability-watchdog.yml") == 288
    assert scheduled_runs_per_day(ROOT, "missing-workflow.yml") is None
