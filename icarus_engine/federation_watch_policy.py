"""Shared freshness and delivery policy for federation health monitors.

This is the single policy table behind ``cl_lab.watch``'s verdicts and
``tools.data_sentinel``'s workflow checks. It is dependency-free apart from
the shared timestamp parser and performs no I/O beyond reading the committed
workflow files whose ``schedule:`` entries define the delivery floors.

Two kinds of bound are represented:

* ``max_age_s`` — how old the latest completed success on ``main`` may be
  before the component is treated as stale.
* ``delivery_floor_24h`` — how many *successful* workflow runs are
  expected in a rolling 24 h window before delivery is treated as failing. The
  two operational lanes can also qualify a named GitHub Actions fallback.
  Native schedule delivery remains separately assessed against the same floor.

Where a bound is derivable it is derived from the workflow file: the cron
entries are expanded and the expected runs/day is multiplied by
``DELIVERY_TOLERANCE``. The canonical gate lives in the sibling repository, so
its schedule is read from ``reppiks490/Icarus@main`` by the monitor's
authenticated GitHub client and passed in as text; the documented default is
used only when that read fails, and the fallback is recorded on the row.
Where a committed schedule exists but cannot be expanded to a daily cadence
(a day-of-month/month/day-of-week restriction), the row is marked
``cadence_unknown`` and delivery is UNKNOWN rather than silently ungated.
Every row can be overridden by environment variable:

    CL_WATCH_<KEY>_MAX_AGE_S
    CL_WATCH_<KEY>_DELIVERY_FLOOR

where ``<KEY>`` is the row key uppercased with non-alphanumerics collapsed to
``_`` (for example ``CL_WATCH_CANONICAL_GATE_MAX_AGE_S``).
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
# not committed here. 26 h catches a full day of silence with an hour of slack;
# this is the fallback only when the sibling workflow cannot be read.
CANONICAL_MAX_AGE_S = 26 * 60 * 60
CANONICAL_DELIVERY_FLOOR_24H = 2

# The consumer contract requires the peer packet's observed_at to be no more
# than 1800 s old. Kept here so assess() reads it like every other bound.
PEER_PACKET_MAX_AGE_S = 30 * 60

CANONICAL_SCHEDULE_REMOTE = {
    "key": "canonical_gate",
    "repo": CANON,
    "ref": "main",
    "path": f"{WORKFLOW_DIR}/live-engine-federation-gate.yml",
}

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
                "is read remotely by the monitor, and 26 h / 2 runs per 24 h is the "
                "conservative fallback when that read fails."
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
        "peer_packet": {
            "mode": "input",
            "max_age_s": PEER_PACKET_MAX_AGE_S,
            "delivery_floor_24h": None,
            "source": (
                "consumer contract: the peer packet's observed_at must be no more "
                "than 1800 s old; 30 min is the existing freshness window."
            ),
        },
    },
    "delivery": {
        "canonical_gate": {
            "repo": CANON,
            "workflow": "live-engine-federation-gate.yml",
            "mode": "scheduled",
            "delivery_floor_24h": CANONICAL_DELIVERY_FLOOR_24H,
            "schedule_remote": dict(CANONICAL_SCHEDULE_REMOTE),
            "automatic_fallback_title": "Canonical federation clock fallback",
            "delivery_max_gap_s": 12 * 60 * 60,
            "source": (
                "default: sibling-repository schedule is read remotely; two "
                "successful deliveries per 24 h remains the floor when that read fails."
            ),
        },
        "interrepo-peer-intelligence": {
            "repo": ENGINE,
            "workflow": "interrepo-peer-intelligence.yml",
            "mode": "chained",
            "peer_packet_history": True,
            "delivery_floor_24h": None,
            "source": (
                "Committed peer packet heartbeats measure delivery for the workflow_dispatch "
                "chain. The largest publication gap uses the peer packet freshness bound."
            ),
        },
        "restored-five-durability-watchdog": {
            "repo": ENGINE,
            "workflow": "restored-five-durability-watchdog.yml",
            "mode": "scheduled",
            "delivery_floor_24h": None,
            "automatic_fallback_title": "Restored watchdog peer heartbeat fallback",
            "automated_upstream_title": "Restored watchdog",
            "delivery_max_gap_s": 30 * 60,
            "source": "derived from the committed schedule during load_policy().",
        },
    },
}

# Data-sentinel bounds. These were previously a private hours table in
# tools/data_sentinel.py, including a 9999-hour "never stale" value for the
# push-triggered tests workflow. ``max_age_h = None`` is the explicit,
# documented way to say "event-driven, no freshness gate"; it is not a number
# large enough to never fire.
SENTINEL_WORKFLOWS = {
    "provider-exhaustive-collection": {
        "workflow": "provider-exhaustive-collection.yml",
        "mode": "scheduled",
        "max_age_h": 3,
        "source": "hourly committed cron; 3 h tolerates two missed ticks.",
    },
    "provider-supplemental-collection": {
        "workflow": "provider-supplemental-collection.yml",
        "mode": "scheduled",
        "max_age_h": 3,
        "source": "hourly committed cron; 3 h tolerates two missed ticks.",
    },
    "provider-supplemental-promote": {
        "workflow": "provider-supplemental-promote.yml",
        "mode": "event",
        "max_age_h": 3,
        "source": "promotion follows the collection cadence it consumes.",
    },
    "native-provider-access": {
        "workflow": "native-provider-access.yml",
        "mode": "scheduled",
        "max_age_h": 8,
        "source": "six-hourly committed cron; 8 h tolerates one missed tick.",
    },
    "external-data-fabric": {
        "workflow": "external-data-fabric.yml",
        "mode": "scheduled",
        "max_age_h": 80,
        "source": "weekday-only committed cron; 80 h covers a weekend plus slack.",
    },
    "cl-lab": {
        "workflow": "cl-lab.yml",
        "mode": "scheduled",
        "max_age_h": 14,
        "source": "three committed runs/day (8 h cadence); 14 h tolerates a miss.",
    },
    "databento-depth-corpus": {
        "workflow": "databento-depth-corpus.yml",
        "mode": "scheduled",
        "max_age_h": 26,
        "source": "two committed runs/day (12 h cadence); 26 h is a full day.",
    },
    "cl-depth-sweep": {
        "workflow": "cl-depth-sweep.yml",
        "mode": "scheduled",
        "max_age_h": 26,
        "source": "two committed runs/day (12 h cadence); 26 h is a full day.",
    },
    "databento-depth-research-context": {
        "workflow": "databento-depth-research-context.yml",
        "mode": "event",
        "max_age_h": 26,
        "source": "triggered by the depth corpus it annotates; 26 h matches it.",
    },
    "depth-vault": {
        "workflow": "depth-vault.yml",
        "mode": "scheduled",
        "max_age_h": 26,
        "source": "daily committed cron; 26 h tolerates one delayed run.",
    },
    "sec-edgar-data": {
        "workflow": "sec-edgar-data.yml",
        "mode": "scheduled",
        "max_age_h": 3,
        "source": "hourly committed cron; 3 h tolerates two missed ticks.",
    },
    "official-economic-events": {
        "workflow": "official-economic-events.yml",
        "mode": "scheduled",
        "max_age_h": 8,
        "source": "six-hourly committed cron; 8 h tolerates one missed tick.",
    },
    "native-five-research": {
        "workflow": "native-five-research.yml",
        "mode": "scheduled",
        "max_age_h": 3,
        "source": "hourly committed cron; 3 h tolerates two missed ticks.",
    },
    "interrepo-peer-intelligence": {
        "workflow": "interrepo-peer-intelligence.yml",
        "mode": "chained",
        "max_age_h": 1,
        "source": "20-minute heartbeat chain; 1 h catches a broken successor.",
    },
    "tests": {
        "workflow": "tests.yml",
        "mode": "event",
        "max_age_h": None,
        "source": "push-triggered; no freshness gate by design (failures still FAILING).",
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
    floor. Callers mark such a schedule UNKNOWN instead of dropping the gate.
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


_CRON_RE = re.compile(r"^\s*-\s*cron:\s*([^\n#]+)", re.MULTILINE)


def crons_from_text(text: str) -> list[str]:
    """Committed ``schedule:`` cron entries in workflow YAML text."""
    return [
        match.strip().strip("\"'")
        for match in _CRON_RE.findall(str(text or ""))
        if match.strip()
    ]


def workflow_crons(path: Path | str) -> list[str]:
    """The committed ``schedule:`` cron entries for one workflow file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return crons_from_text(text)


def _expected_from_crons(crons: list[str]) -> int | None:
    if not crons:
        return None
    parsed = [cron_runs_per_day(cron) for cron in crons]
    if any(value is None for value in parsed):
        return None
    return sum(value for value in parsed if value is not None)


def scheduled_runs_per_day(root: Path | str, workflow: str) -> int | None:
    """Expected scheduled runs/day from the committed workflow file, if derivable."""
    return _expected_from_crons(workflow_crons(Path(root) / WORKFLOW_DIR / workflow))


def _derive_delivery(root: Path | str, row: dict, remote_texts=None, remote_errors=None) -> None:
    if row.get("mode") == "chained":
        row["delivery_floor_24h"] = None
        row["cadence_unknown"] = False
        row["schedule_derivation"] = "chained-peer-packet-history"
        return

    remote = row.get("schedule_remote")
    if isinstance(remote, dict):
        key = remote.get("key")
        label = f"{remote['repo']}@{remote['ref']}:{remote['path']}"
        text = (remote_texts or {}).get(key)
        row["schedule_source"] = label
        if text is None:
            reason = (remote_errors or {}).get(key) or "remote workflow content unavailable"
            row["schedule_derivation"] = "default-fallback"
            row["schedule_fallback_reason"] = f"{reason} ({label})"
            if row.get("delivery_floor_24h") is None:
                row["cadence_unknown"] = True
                row["source"] = (
                    f"remote schedule {label} could not be read and no documented "
                    "default floor exists; delivery is UNKNOWN (fail closed)."
                )
            else:
                row["source"] = (
                    f"default: remote schedule {label} could not be read "
                    f"({reason}); using the documented default floor of "
                    f"{row['delivery_floor_24h']} successful run(s)/24 h until the "
                    "read succeeds."
                )
            return
        crons = crons_from_text(text)
        row["schedule_derivation"] = "remote"
        row["schedule_fallback_reason"] = None
        row["remote_crons"] = crons
        expected = _expected_from_crons(crons)
        if expected is None:
            row["cadence_unknown"] = True
            row["delivery_floor_24h"] = None
            row["source"] = (
                f"remote schedule {label} ({', '.join(crons) or 'no cron entries'}) "
                "does not expand to a daily cadence; delivery is UNKNOWN (fail closed)."
            )
            return
        row["cadence_unknown"] = False
        row["expected_runs_24h"] = expected
        floor = max(1, int(expected * DELIVERY_TOLERANCE))
        row["delivery_floor_24h"] = floor
        row["source"] = (
            f"derived from {label}: {expected} scheduled runs/24 h; "
            f"floor is {int(DELIVERY_TOLERANCE * 100)}% = {floor}."
        )
        return

    row["schedule_source"] = f"{WORKFLOW_DIR}/{row['workflow']}"
    row["schedule_derivation"] = "committed"
    expected = scheduled_runs_per_day(root, row["workflow"])
    row["expected_runs_24h"] = expected
    if expected is None:
        row["cadence_unknown"] = True
        row["delivery_floor_24h"] = None
        row["source"] = (
            f"no derivable daily cadence in {WORKFLOW_DIR}/{row['workflow']} "
            "(cron missing, or restricted to day-of-month/month/day-of-week); "
            "delivery is UNKNOWN (fail closed)."
        )
        return
    row["cadence_unknown"] = False
    floor = max(1, int(expected * DELIVERY_TOLERANCE))
    row["delivery_floor_24h"] = floor
    row["source"] = (
        f"derived from {WORKFLOW_DIR}/{row['workflow']}: {expected} scheduled "
        f"runs/24 h; floor is {int(DELIVERY_TOLERANCE * 100)}% = {floor}."
    )


def load_policy(root: Path | str = ".", env=None, remote_texts=None, remote_errors=None) -> dict:
    """Resolve the shared policy table for ``root``, applying env overrides.

    ``remote_texts`` maps a remote schedule row key to the workflow file text
    read from its repository; ``remote_errors`` maps the same key to the read
    failure. Returns ``{"components": {...}, "delivery": {...},
    "policy_version": 2}``. Every row carries its bound, floor, mode, source,
    derivation state and the override variable names, so it can be serialized
    into a health record and reused without importing the monitor.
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
                _derive_delivery(root, row, remote_texts=remote_texts, remote_errors=remote_errors)
                if row.get("delivery_floor_24h") is not None:
                    row["delivery_floor_24h"] = _positive_int(
                        environment.get(floor_env), row["delivery_floor_24h"]
                    )
    policy["policy_version"] = 2
    return policy


def load_sentinel_policy(env=None) -> dict:
    """Resolve data-sentinel workflow bounds from the same shared table.

    ``max_age_h = None`` means the workflow is event-driven and has no
    freshness gate; failures are still reported by the latest conclusion.
    Overrides use ``CL_SENTINEL_<KEY>_MAX_AGE_H``.
    """
    environment = os.environ if env is None else env
    policy = copy.deepcopy(SENTINEL_WORKFLOWS)
    for key, row in policy.items():
        env_name = f"CL_SENTINEL_{_env_key(key)}_MAX_AGE_H"
        row["env_max_age_h"] = env_name
        row["max_age_h"] = _positive_int(environment.get(env_name), row.get("max_age_h"))
    return policy
