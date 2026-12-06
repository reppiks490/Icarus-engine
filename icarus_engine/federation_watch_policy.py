"""Shared freshness and delivery policy for federation health monitors.

This is the single policy table behind ``cl_lab.watch``'s verdicts and, later,
``tools.data_sentinel``'s workflow checks. It is dependency-free (stdlib only)
and performs no I/O beyond reading the committed workflow files whose
``schedule:`` entries define the delivery floors.

Two kinds of bound are represented:

* ``max_age_s`` — how old the latest completed success on ``main`` may be
  before the component is treated as stale.
* ``delivery_floor_24h`` — how many ``schedule``-triggered runs are expected in
  a rolling 24 h window before delivery is treated as failing.

Where a bound is derivable it is derived from the committed workflow file:
the cron entries are expanded and the expected runs/day is multiplied by
``DELIVERY_TOLERANCE``. Where it is not derivable (a scheduled workflow that
lives in a sibling repository) a documented conservative default is used.
Every row can be overridden by environment variable:

    CL_WATCH_<KEY>_MAX_AGE_S
    CL_WATCH_<KEY>_DELIVERY_FLOOR

where ``<KEY>`` is the row key uppercased with non-alphanumerics collapsed to
``_`` (for example ``CL_WATCH_CANONICAL_GATE_MAX_AGE_S``).

Defaults and their derivation live in ``DEFAULTS`` below so a reviewer can see
them without reading the monitor. ``load_policy`` returns plain dictionaries so
the JSON verdict and, later, the data sentinel can consume the same table.
"""
from __future__ import annotations

import copy
import os
import re
from pathlib import Path

ENGINE = "reppiks490/Icarus-engine"
CANON = "reppiks490/Icarus"
WORKFLOW_DIR = ".github/workflows"

# A missed GitHub cron is common; requiring the full cadence would page on
# ordinary scheduler jitter. Half the committed cadence still catches a stalled
# or disabled workflow while tolerating one missed interval.
DELIVERY_TOLERANCE = 0.5

# Event-triggered workflows have no committed schedule. A quarter is well
# beyond this repository's merge cadence, while still catching a workflow that
# has been disabled or whose trigger stopped firing. Override per row when a
# component is expected to be quiet for longer.
EVENT_DRIVEN_MAX_AGE_S = 45 * 24 * 60 * 60

# The canonical gate lives in the sibling Icarus repository, so its schedule is
# not committed here. 26 h catches a full day of silence with an hour of slack.
CANONICAL_MAX_AGE_S = 26 * 60 * 60
CANONICAL_DELIVERY_FLOOR_24H = 1

DEFAULTS = {
    "components": {
        "canonical_gate": {
            "repo": CANON,
            "workflow": "live-engine-federation-gate.yml",
            "mode": "scheduled",
            "max_age_s": CANONICAL_MAX_AGE_S,
            "delivery_floor_24h": CANONICAL_DELIVERY_FLOOR_24H,
            "source": (
                "default: the canonical gate lives in reppiks490/Icarus; its schedule "
                "is not committed here. 26 h / 1 run per 24 h is the conservative "
                "default for a scheduled gate."
            ),
        },
        "engine_event_contract": {
            "repo": ENGINE,
            "workflow": "brain-federation-contract.yml",
            "mode": "event",
            "max_age_s": EVENT_DRIVEN_MAX_AGE_S,
            "delivery_floor_24h": None,
            "source": (
                "default: push/path-triggered workflow with no committed schedule; "
                "45 days is the conservative dead-workflow ceiling."
            ),
        },
        "engine_tests": {
            "repo": ENGINE,
            "workflow": "tests.yml",
            "mode": "event",
            "max_age_s": EVENT_DRIVEN_MAX_AGE_S,
            "delivery_floor_24h": None,
            "source": (
                "default: push-triggered workflow with no committed schedule; "
                "45 days is the conservative dead-workflow ceiling."
            ),
        },
    },
    "delivery": {
        "canonical_gate": {
            "repo": CANON,
            "workflow": "live-engine-federation-gate.yml",
            "mode": "scheduled",
            "delivery_floor_24h": CANONICAL_DELIVERY_FLOOR_24H,
            "source": (
                "default: sibling-repository schedule not committed here; one "
                "scheduled run per 24 h proves the gate is still alive."
            ),
        },
        "interrepo-peer-intelligence": {
            "repo": ENGINE,
            "workflow": "interrepo-peer-intelligence.yml",
            "mode": "chained",
            "delivery_floor_24h": None,
            "source": (
                "committed schedule seeds a workflow_dispatch chain; chained "
                "delivery cannot be measured by schedule-triggered run counts."
            ),
        },
        "restored-five-durability-watchdog": {
            "repo": ENGINE,
            "workflow": "restored-five-durability-watchdog.yml",
            "mode": "scheduled",
            "delivery_floor_24h": None,
            "source": "derived from the committed schedule during load_policy().",
        },
    },
}


def _env_key(key: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", key.upper()).strip("_")


def _positive_int(raw, default):
    """Parse an override; an invalid override falls back to the documented default."""
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _field_values(field: str, low: int, high: int) -> list[int]:
    """Expand one cron field (``*``, ``a-b``, ``a-b/n``, ``*/n``, comma lists)."""
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise ValueError("empty cron field part")
        step = 1
        if "/" in part:
            part, raw_step = part.split("/", 1)
            step = int(raw_step)
            if step < 1:
                raise ValueError("cron step must be positive")
        if part == "*":
            start, end = low, high
        elif "-" in part:
            raw_start, raw_end = part.split("-", 1)
            start, end = int(raw_start), int(raw_end)
        else:
            start = end = int(part)
        if start < low or end > high or start > end:
            raise ValueError(f"cron field out of range: {field!r}")
        values.update(range(start, end + 1, step))
    return sorted(values)


def cron_runs_per_day(expression: str) -> int | None:
    """Runs per calendar day for a five-field cron, or None when not derivable.

    Day-of-month, month and day-of-week restrictions are deliberately not
    modelled: a weekly schedule would otherwise be compared against a daily
    floor. Callers use the documented default when this returns None.
    """
    fields = str(expression or "").split()
    if len(fields) != 5:
        return None
    minute, hour, dom, month, dow = fields
    if any(part != "*" for part in (dom, month, dow)):
        return None
    try:
        minutes = _field_values(minute, 0, 59)
        hours = _field_values(hour, 0, 23)
    except (TypeError, ValueError):
        return None
    return len(minutes) * len(hours)


def workflow_crons(path: Path | str) -> list[str]:
    """The committed ``schedule:`` cron entries for one workflow file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return [
        match.strip().strip("\"'")
        for match in re.findall(r"^\s*-\s*cron:\s*([^\n#]+)", text, re.MULTILINE)
        if match.strip()
    ]


def scheduled_runs_per_day(root: Path | str, workflow: str) -> int | None:
    """Expected scheduled runs/day from the committed workflow file, if derivable."""
    crons = workflow_crons(Path(root) / WORKFLOW_DIR / workflow)
    if not crons:
        return None
    parsed = [cron_runs_per_day(cron) for cron in crons]
    if any(value is None for value in parsed):
        return None
    return sum(value for value in parsed if value is not None)


def _derive_delivery(root: Path | str, row: dict) -> None:
    if row.get("mode") == "chained":
        row["delivery_floor_24h"] = None
        return
    expected = scheduled_runs_per_day(root, row["workflow"])
    row["expected_runs_24h"] = expected
    if expected is None:
        # A row with a documented default (the canonical gate's schedule lives in
        # the sibling repository) keeps that floor rather than losing its gate.
        if row.get("delivery_floor_24h") is not None:
            return
        row["delivery_floor_24h"] = None
        row["source"] = (
            f"no derivable schedule in {WORKFLOW_DIR}/{row['workflow']}; "
            "delivery is not gated for this workflow."
        )
        return
    floor = max(1, int(expected * DELIVERY_TOLERANCE))
    row["delivery_floor_24h"] = floor
    row["source"] = (
        f"derived from {WORKFLOW_DIR}/{row['workflow']}: {expected} scheduled "
        f"runs/24 h; floor is {int(DELIVERY_TOLERANCE * 100)}% = {floor}."
    )


def load_policy(root: Path | str = ".", env=None) -> dict:
    """Resolve the shared policy table for ``root``, applying env overrides.

    Returns ``{"components": {...}, "delivery": {...}, "policy_version": 1}``.
    Every row carries its bound, floor, mode, source and the override variable
    names, so it can be serialized into a health record and reused by
    ``tools.data_sentinel`` without importing the monitor.
    """
    environment = os.environ if env is None else env
    policy = copy.deepcopy(DEFAULTS)
    for section in ("components", "delivery"):
        for key, row in policy[section].items():
            prefix = _env_key(key)
            max_env = f"CL_WATCH_{prefix}_MAX_AGE_S"
            floor_env = f"CL_WATCH_{prefix}_DELIVERY_FLOOR"
            row["env_max_age"] = max_env
            row["env_delivery_floor"] = floor_env
            if section == "components":
                row["max_age_s"] = _positive_int(
                    environment.get(max_env), row.get("max_age_s")
                )
            if section == "delivery":
                _derive_delivery(root, row)
                if row.get("delivery_floor_24h") is not None:
                    row["delivery_floor_24h"] = _positive_int(
                        environment.get(floor_env), row["delivery_floor_24h"]
                    )
    policy["policy_version"] = 1
    return policy
