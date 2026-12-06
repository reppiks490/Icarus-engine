from pathlib import Path

from icarus_engine.federation_watch_policy import (
    cron_runs_per_day,
    load_policy,
    scheduled_runs_per_day,
    workflow_crons,
)

ROOT = Path(__file__).parents[1]


def test_committed_cron_entries_are_expanded():
    assert cron_runs_per_day("17 0,6,12,18 * * *") == 4
    assert cron_runs_per_day("2-52/10 * * * *") == 144
    assert cron_runs_per_day("*/15 * * * *") == 96
    # A weekday restriction is not a daily cadence; callers use the documented
    # default rather than comparing a weekly schedule to a daily floor.
    assert cron_runs_per_day("0 9 * * 1-5") is None
    assert cron_runs_per_day("not a cron") is None


def test_policy_derives_floors_from_the_committed_workflows():
    policy = load_policy(ROOT)
    watchdog = policy["delivery"]["restored-five-durability-watchdog"]
    assert watchdog["expected_runs_24h"] == 288
    assert watchdog["delivery_floor_24h"] == 144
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
    assert canonical["delivery_floor_24h"] == 1
    assert canonical["source"].startswith("default:")
    assert policy["components"]["engine_event_contract"]["max_age_s"] == 45 * 24 * 60 * 60
    assert policy["components"]["engine_tests"]["max_age_s"] == 45 * 24 * 60 * 60
    assert policy["delivery"]["canonical_gate"]["delivery_floor_24h"] == 1


def test_policy_env_overrides_are_applied():
    policy = load_policy(ROOT, env={
        "CL_WATCH_CANONICAL_GATE_MAX_AGE_S": "60",
        "CL_WATCH_RESTORED_FIVE_DURABILITY_WATCHDOG_DELIVERY_FLOOR": "7",
    })
    assert policy["components"]["canonical_gate"]["max_age_s"] == 60
    assert policy["delivery"]["restored-five-durability-watchdog"]["delivery_floor_24h"] == 7
    assert policy["components"]["canonical_gate"]["env_max_age"] == "CL_WATCH_CANONICAL_GATE_MAX_AGE_S"


def test_workflow_crons_and_derivation_are_read_from_the_named_file():
    assert workflow_crons(ROOT / ".github/workflows/restored-five-durability-watchdog.yml") == [
        "2-52/10 * * * *", "7-57/10 * * * *"]
    assert scheduled_runs_per_day(ROOT, "restored-five-durability-watchdog.yml") == 288
    assert scheduled_runs_per_day(ROOT, "missing-workflow.yml") is None
