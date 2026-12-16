# State Coordination Authority Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove misleading legacy owner and coordination instructions from the Engine's mandatory state entrypoint while retaining its dated research and credential evidence.

**Architecture:** `ICARUS_STATE.md` remains the technical history and research authority. `reppiks490/icarus-owner-actions` remains the live coordination authority. Add documentation-contract tests in `tests/` and change only coordination/freshness prose in the state document.

**Tech Stack:** Markdown, Python 3.11+ / pytest, GitHub Actions.

**Spec:** `AGENTS.md`, `coordination/README.md`, and `reppiks490/icarus-owner-actions/coordination/START_HERE.md`.

## Global Constraints

- Existing 2026-10-16 provider/research receipts remain historically dated; do not upgrade them to current status.
- Model-family ownership in legacy boards is not a current task lock.
- No credentials, licensed raw data, live broker arming, runtime restart, or trading change.
- Coordinate through a current session and PLAN/CLAIM; isolate the repair from other active paths.
- Do not change delivery thresholds or existing federation repairs.

## Review Focus

1. A new chat reading the state entrypoint must learn the current coordination authority.
2. A new chat must not believe old model-specific boards reserve files or tasks.
3. Stale provider snapshots must remain clearly historical, not silently promoted to current evidence.
4. Technical ownership of the runtime must still distinguish canonical `Icarus` from the Engine satellite.
5. Execution must remain disabled regardless of documentation freshness.

---

### Task 1: Regression coverage for canonical work ownership

**Files:**
- Create: `tests/test_state_coordination_contract.py`
- Modify later: `ICARUS_STATE.md`

**Interfaces:** Text-only contract: `ICARUS_STATE.md` points to owner-actions and labels old boards historical.

- [ ] **Step 1: Write tests** that reject stale board-as-ownership instructions and require central bus, dated evidence, and live-execution-disabled rules.
- [ ] **Step 2: Verify RED.** Run: `pytest tests/test_state_coordination_contract.py -q`. Expected: at least one failed assertion against the unchanged 2026-10-16 state file.
- [ ] **Step 3: Update the state entrypoint.** Preserve all research/provider numbers and timestamps; replace Section 6 and 7 with central authority and historical-board references. Clarify last verified timestamp as a dated technical snapshot.
- [ ] **Step 4: Verify GREEN.** Run: `pytest tests/test_state_coordination_contract.py -q`. Expected: all tests pass.
- [ ] **Step 5: Run full repository suite.** Run: `pytest tests tests_engine -q`. Expected: pass or accurately report existing independent failures.
- [ ] **Step 6: Publish reviewable PR.** Include run IDs, exact head, scope and central coordination handoff. Do not merge without review and required CI.

## Self-review

This is a bounded documentation contract repair. No changes to provider state, code, broker authority, or other agent work.
