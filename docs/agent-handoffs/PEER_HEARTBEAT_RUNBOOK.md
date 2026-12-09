# Peer-heartbeat runbook

Operational reference for
`.github/workflows/interrepo-peer-intelligence.yml`. This is the Engine-side
runbook: chain mechanics, verification, failure modes, and recovery. The
cross-repository status and ownership record lives in
`reppiks490/icarus-owner-actions:coordination/handoffs/`; do not duplicate it
here.

The consumer contract requires the peer packet's `observed_at` to be no more
than **1800 s** old. The heartbeat owns its own clock because this repository's
short crons fire only a handful of times per day and scheduled-only
`workflow_run` events left multi-hour holes.

## 1. Chain semantics

- One run holds the concurrency group `interrepo-peer-intelligence`; at most one
  more waits as **pending**. `cancel-in-progress: false` means a newly queued
  run replaces the *pending* one, never interrupts the running writer.
- Every entry point is chain-mode: `workflow_run`, `push`, `schedule`, and
  `workflow_dispatch` all set `CHAIN_MODE` true unless the dispatch input
  `mode=single` is chosen. A run that replaces the pending successor therefore
  dispatches its own replacement when it starts.
- The first step queues the successor **before checkout, setup, or export**. The
  chain therefore survives a failed checkout, Python install, export, rebase, or
  push: a replacement is already waiting.
- A pending run is not a broken chain. Replaced-pending runs are normal. Never
  dispatch duplicates to "unstick" a pending run; that replaces the legitimate
  successor and can strand the chain.
- `timeout-minutes: 350` keeps the job under GitHub's six-hour ceiling: 15
  refreshes at 1200 s need 14 sleeps (280 min) plus export overhead. The
  successor is queued before that window starts.
- The running job keeps the workflow definition it started with. A successor is
  dispatched with `--ref main`, so a merged workflow change takes effect on the
  **next** successor, not on the current run.

## Automated delivery and the native scheduler

The peer publisher checks watchdog delivery every minute while it waits for
its next 20-minute packet refresh. The existing fallback guard defers to an
active watchdog, a run started within five minutes, or a completion within one
minute. This keeps ordinary runner time inside the existing five-minute cadence
and gives failed runs the same retry spacing. Every third packet
refresh also requests a health assessment. The canonical Icarus gate has its
own GitHub Actions clock, which checks the usual bilateral gate hourly and
requests it when automatic delivery has been idle for four hours.

The health report preserves native `schedule` attempts, successes, and verdict.
The operational verdict also counts successful fallback runs on the originating
repository's `main` with the configured fallback title and GitHub Actions bot
identity. The restored watchdog also counts its configured upstream-completion
runs as a separate category. GitHub must identify the exact watchdog workflow
and display title on Engine main. The operational verdict requires the same
24-hour floors of two canonical successes and 144 watchdog successes, plus
bounded completion gaps of 12 hours and 30 minutes,
respectively. Direct manual dispatches and failed or pending attempts do not
qualify. Use the hosted rolling window to verify recovery. An operational
GREEN result and a native cron RED result can coexist in the same report.

## 2. Why the queue step stays inline

The queue step (`- name: Queue the successor heartbeat before setup can fail`)
runs `gh workflow run ... --repo "$GITHUB_REPOSITORY" --ref main -f mode=chain`
directly in the job, before `actions/checkout@v4`.

It cannot call a checked-out `tools/peer_heartbeat.sh`: there is no checkout
yet, and adding a checkout ahead of it reintroduces exactly the strandable
window closed by #296 — a failed checkout or setup would then prevent the
successor from ever being queued while the pending slot sits empty. Hosted
runners preinstall `gh`, and an explicit `--repo` needs no local checkout.

The export and push loops run **after** checkout and could be extracted to a
script later; that is a separate refactor. Do not move the queue step behind a
checkout to enable it.

## 3. Verification

`gh workflow run` prints no run ID. Find the successor by event and creation
time, not by assuming a number.

```bash
# Who is writing, and what is queued behind it
gh run list --workflow=interrepo-peer-intelligence.yml --status in_progress \
  --json databaseId,headSha,startedAt,event
gh run list --workflow=interrepo-peer-intelligence.yml --status pending \
  --json databaseId,headSha,createdAt,event

# First-step proof on a specific run
gh run view <run-id> --log | grep -E "PEER_HEARTBEAT_SUCCESSOR_QUEUED|Successor dispatch|PEER_HEARTBEAT_REFRESH"

# The successor it queued (created after the run started)
gh run list --workflow=interrepo-peer-intelligence.yml --event workflow_dispatch \
  --limit 5 --json databaseId,status,headSha,createdAt

# Per-refresh markers in the export step
gh run view <run-id> --log | grep -E "PEER_HEARTBEAT_REFRESH|PEER_HEARTBEAT_CHAIN_WINDOW_COMPLETE"
```

Expected markers:

| Marker | Meaning |
|---|---|
| `PEER_HEARTBEAT_SUCCESSOR_QUEUED=1` | Dispatch succeeded; `DISPATCHED=1` is in `$GITHUB_ENV`. |
| `PEER_HEARTBEAT_SUCCESSOR_QUEUED=0` | Single mode, or all three attempts failed. |
| `DISPATCHED=1` / `DISPATCHED=0` | Written to `$GITHUB_ENV` for the export step's guard; **not echoed to the log**. Verify its effect by the export path. |
| `PEER_HEARTBEAT_REFRESH=<n>` | One export iteration started (`1`..`15`). |
| `PEER_HEARTBEAT_CHAIN_WINDOW_COMPLETE=1` | All 15 refreshes finished. |

Packet freshness:

```bash
gh api -H "Accept: application/vnd.github.raw" \
  "repos/reppiks490/Icarus-engine/contents/automation_intelligence/interrepo/latest.json?ref=main" \
  | python -c "import sys,json,datetime as d; p=json.load(sys.stdin); t=d.datetime.fromisoformat(p['observed_at'].replace('Z','+00:00')); print(p['observed_at'], int((d.datetime.now(d.timezone.utc)-t).total_seconds()))"

gh api "repos/reppiks490/Icarus-engine/commits?path=automation_intelligence/interrepo/latest.json&per_page=5" \
  --jq '.[] | "\(.sha[0:8]) \(.commit.committer.date)"'
```

`DISPATCHED` is consumed by the guard, not printed. A dispatch failure is
visible as `Successor dispatch failed after 3 attempts...`; in that case the run
exports exactly one refresh and exits nonzero. A healthy chain instead shows
`PEER_HEARTBEAT_REFRESH=1` through `=15`.

A healthy snapshot shows a packet under 1800 s old and heartbeat commits about
20 minutes apart (`federation: heartbeat Icarus peer intelligence [skip ci]`).
Attribute a refresh to its producing run by the run's start/end window, not by
the packet commit author alone.

## 4. Failure modes and recovery

| Failure | What happens | Recovery |
|---|---|---|
| All three dispatch attempts fail | `DISPATCHED=0`; the export step runs `refresh_packet 1` once, then exits 1 visibly. No successor. | External `cl-federation-watch` and the 4x-daily schedule (`17 0,6,12,18 * * *`) restart the chain; the next event-triggered run also dispatches. |
| Runner never starts the job | Nothing is queued; the pending slot may hold an older run. | Schedule/watch, then a deliberate manual `gh workflow run interrepo-peer-intelligence.yml --ref main -f mode=chain`. |
| Job hits the 350-minute timeout | The run is killed before `PEER_HEARTBEAT_CHAIN_WINDOW_COMPLETE`; on a chain-mode run whose dispatch succeeded, the successor is already queued. | None needed; verify the successor starts. If dispatch had failed, treat it as the dispatch-failure row. |
| A mid-loop export, rebase, or push fails | `refresh_packet` returns 1 and `set -euo pipefail` fails the job visibly. Successor already queued. | Inspect the first failing marker; the successor continues the clock. |
| Rebase conflict with `origin/main` | The function aborts the rebase and refuses unsafe automatic resolution. | Resolve manually on a branch; do not let the workflow guess. |
| Export produces no change | The step fails: a heartbeat requires a fresh `observed_at`. | Investigate the exporter; do not weaken the check. |
| Staged files outside `automation_intelligence/interrepo/latest.json` | The step refuses the mutation and fails. | Fix the exporter scope; never stage around it. |
| Push loses five optimistic races | The step fails visibly after five rebases. | The successor retries; investigate only if it repeats. |
| Packet older than 1800 s | Consumer freshness contract fails. | Check chain state, then restart deliberately; do not lower the bound. |

`workflow_dispatch` with `mode=single` exports once and queues nothing. Use it
for a one-off refresh, never as the steady state.

## 5. Structural gates

`tests_engine/test_peer_export_workflow.py` enforces the ordering, not just the
presence of strings:

- The first step under `steps:` is the queue step.
- The dispatch precedes both the first `refresh_packet 1` and
  `actions/checkout@v4`.
- The retry assertion is scoped to the queue step. A bare
  `for attempt in 1 2 3` would also match the push loop's
  `for attempt in 1 2 3 4 5`, so deleting the dispatch retry would not fail.
- The `DISPATCHED` guard's index precedes the first export.
- No four-space (job-level) `if:` may skip the export job; a skipped job still
  consumes the single pending slot without replacing the chain.
- `HEARTBEAT_SECONDS=1200`, `MAX_REFRESHES=15`, `timeout-minutes=350`,
  `actions: write`, and all four entry points remain present.

```bash
cd <engine-worktree>
PYTHONPATH=. python -m pytest tests_engine/test_peer_export_workflow.py tests_engine/test_interrepo_bridge.py -q
# expected: 29 passed
```

Each ordering assertion is mutation-checked. Inserting a dummy setup step before
the queue step, adding a job-level `if: false`, or moving the `DISPATCHED` guard
after the first export each makes the contract fail; restoring the workflow
passes.

## 6. Do not

- Do not force-push the heartbeat branch or rewrite main to "clean up" a push
  race; the workflow uses optimistic non-force pushes by design.
- Do not dispatch duplicates to unstick a pending run; the newest pending run is
  the successor.
- Do not induce a dispatch failure in this repository while the chain is live:
  the queue step hardcodes `--ref main` into the same concurrency group, so a
  scratch branch does not isolate the test and can replace the real successor.
  Use a fork or a renamed copy with its own group.
- Do not cancel the slot holder to make a pending run start.
- Do not lower the 1800 s freshness bound, the source-contract assertions, or the
  lane-witness checks to make CI pass.
- Do not arm live broker execution or reinterpret paper connectivity as live
  authorization.
- Do not edit the workflow on main during a live window without accounting for
  the run it will replace; the current job keeps its own definition, the next
  successor reads main.
