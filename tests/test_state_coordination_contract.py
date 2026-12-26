"""Guard the mandatory state entrypoint against obsolete model-specific ownership."""
from pathlib import Path


STATE = Path(__file__).resolve().parents[1] / "ICARUS_STATE.md"


def test_state_points_agents_at_current_central_coordination():
    text = STATE.read_text(encoding="utf-8").lower()
    for required in (
        "reppiks490/icarus-owner-actions",
        "coordination/start_here.md",
        "coordination/active.md",
        "coordination/collisions.json",
        "coordination/owner_status.json",
        "plan",
        "claim",
    ):
        assert required in text, required


def test_state_does_not_treat_historical_boards_as_live_locks():
    text = STATE.read_text(encoding="utf-8").lower()
    assert "legacy" in text and "historical" in text
    assert "claim a task there before starting" not in text
    assert "live task lists: `coordination/board/" not in text
    assert "| strategy research, agents, vault, this file | claude" not in text


def test_state_distinguishes_older_research_from_live_health():
    text = STATE.read_text(encoding="utf-8").lower()
    assert "last verified: 2026-10-16" in text
    assert "historical snapshot" in text
    assert "automation_intelligence/cl_lab/federation_health.json" in text
    assert "execution_authorized" in text and "false" in text
