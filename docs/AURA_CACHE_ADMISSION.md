# AURA retained-cache admission diagnostics

This command turns a provider manifest's cache claim into bounded, observable
checks of the actual retained bytes. It reads five pinned public manifests and
six specified compressed Tiingo IEX-endpoint files. It verifies content identity,
row schema, finite numeric types, timestamp uniqueness/order, and a frozen
312-position timestamp grid. It publishes only hashes, counts, source identities,
recorded receipt bounds, and fixed diagnostic codes.

**A successful audit does not enroll a dataset or run a scientific experiment.**
It deliberately returns `ready_for_native_worker=false`,
`scientific_evaluation_performed=false`, `dataset_enrolled=false`,
`labels_exported=false`, and both execution/production authority flags false.
No return label, correlation, permutation, p-value, model, ranking, or trading
result is calculated. Governing research and holdout rules are unchanged.

## Fixed case and trust boundary

The reviewed recipe is [the pinned plan](../config/aura_cache_admission_v1.json).
Its universe is QQQ, SPY, NVDA, AAPL, MSFT, AVGO, the existing collector's fixed
six-name IEX universe. Its four dates are December 3, 4, 7 and 8, 2026. The grid
contains all thirteen literal timestamp labels from 14:30 through 15:30 UTC
inclusive at five-minute intervals: 13 × 4 × 6 = **312 positions**.

The feature-side audit checks the already published `realized_vol_20d_pct` value
for each symbol in each earlier manifest. It verifies six finite, distinct values
without republishing them. It does not reconstruct old features from a newly
adjusted daily-price history. The raw feature caches are not needed for this
specific persisted-snapshot check, and their availability is not claimed.

| Purpose | Immutable manifest revision | Expected Git blob |
|---|---|---|
| G1 feature | `28bf6fff30215b587b2c7cc7554b992d7b7728dc` | `2c05dac70094eba3097cdfa640540adeefc71623` |
| G2 feature | `6211f338492705970f1f07452feb32af1fd53cc3` | `44730e49e647b6e8d06a1a7db6c6ff4b3a6c3a52` |
| G3 feature | `f5a8ffec0dd744b9d21b7ed2978f7709244338cc` | `d56e86638c804a9f09e5df06114b8dc9eb7b1a51` |
| G4 feature | `9461feb8314d082c394aca6fa79d1a5d5d3d5aad` | `fa6e4639565b8ed393f506c4d97028b2a5c94dc3` |
| Later cache contract | `78b48d488aa9b423214850dbc7cd2fadfd821179` | `e5bcaa765f930fabe999db07560d86968345be48` |

Each revision names `automation_intelligence/cl_lab/external_data_fabric.json`.
The prepare command downloads only these five public GitHub source files. It
requires their exact Git blob hashes before writing them to a new directory.
It has no provider endpoint, credential resolver, token input, or collector call.
The audit command is offline and checks those same blobs again.

The exact cache key is **`external-data-48249409601`**. The outcome manifest
records SHA-256 of each compressed gzip file under `tiingo/iex/SYMBOL.json.gz`,
its compressed size, 390 rows per symbol, and its timestamp range. The command
checks actual file bytes against those records before decompression. An exact
cache hit with a wrong file hash fails, and a different cache key with plausible
file content also fails. The job neither saves the cache nor falls back to a newer
or older key.

The plan is a reviewed operator input, not a self-authenticating signature. A
consumer must know the expected source/plan identity and trust the workflow
execution context. The report binds the canonical plan hash, original plan-file
hash, actual module hash, and its matching committed Git revision. It explicitly
states that historical job logs were not rechecked by this job. Historical clock
bounds are the separately reviewed Actions-log observations in the plan, rather
than independently authenticated time attestations made by this script.

## Three scientific blockers remain

1. **No governing development enrollment.** `ICARUS_STATE.md` says to tune before
   October 1, 2025, hold out after it, and begin forward evidence at registration.
   This task found no verified independent-development exception for the proposed
   December study. The native AURA worker admits development datasets only. This
   auditor leaves the partition `unassigned`; it cannot relabel a protected study.
2. **IEX interval boundaries are unverified.** The pinned collector requests
   `resampleFreq=5min` and OHLCV columns, but does not specify `timeBinType`.
   The primary IEX request documentation inspected for this task did not establish
   the historical start-versus-end timestamp convention. Checking a literal 14:30
   timestamp does not prove a bar closed then. The audit does not emit
   `label_end_at` or manufacture a one-hour return.
3. **The historical receiver mapping is unapproved.** A successful manifest push
   proves an upper bound for the Engine GitHub-native evidence-storage receiver.
   It does not prove that a newly run AURA process or the owner's desktop physically
   received that snapshot at the same historical time. An eventual observation
   adapter needs an explicitly accepted receiver-qualified contract.

The full thirteen-label grid supports either later-proved interval convention
without choosing endpoints based on returns. Missing labels do not trigger
interpolation, forward fill, shorter windows, replacement dates, or symbol removal.
Even complete numerical coverage leaves all three scientific gates blocked.

## Receipt clocks and scope

The collector sets `generated_at` before provider requests, so that field is never
promoted to local receipt. The plan separately records final collection stdout,
cache-save completion, and final successful manifest push from the actual jobs.
The auditor checks their ordering and rounds completion/receipt bounds **upward**
to integer seconds, including nonzero fractions smaller than one microsecond.

The four evidence-storage receipt upper bounds are December 2 17:50:43Z,
December 4 11:16:15Z, December 5 03:49:42Z, and December 8 07:52:47Z. Each precedes
its corresponding proposed decision. These are persistence bounds for complete
collector-derived snapshots, not original exchange publication times.

The later cache was saved by [run 48249409601, job 148115796625](https://github.com/reppiks490/Icarus-engine/actions/runs/48249409601/job/148115796625)
on December 9 at 07:08:32.3836049Z. An independent
[CL consumer job](https://github.com/reppiks490/Icarus-engine/actions/runs/48327067259/job/148384984854)
reported an actual 2,683,331-byte restore of that exact key at 14:48:33.4255145Z.
Those historical observations do not guarantee current retention. The new workflow
must perform a fresh exact-key restore before availability is reported.

## Running the diagnostic

Use Linux/POSIX descriptor-relative file support and a clean committed source
checkout. The source command uses only the standard library; tests need pytest.
Choose new snapshot and report locations outside the source and cache trees:

```bash
python -m tools.aura_cache_admission prepare-snapshots \
  --snapshots /tmp/aura-public-manifests

python -m tools.aura_cache_admission audit \
  --snapshots /tmp/aura-public-manifests \
  --cache .external_data_cache \
  --cache-hit true \
  --matched-key external-data-48249409601 \
  --output /tmp/aura-admission-report/summary.json
```

The cache-hit arguments must come from a verified restore receipt, as they do in
the workflow. Supplying them manually is an operator assertion, not proof that
GitHub restored anything. Exact bytes still have to match the pinned contract.

Existing report files are not overwritten. New reports cannot be placed inside
the implementation checkout, snapshot tree, or cache tree, including through a
symlink alias. Snapshot preparation also refuses the implementation/cache trees.
Both writers traverse from the filesystem root using retained directory handles
and no-follow opens. Missing parents are created relative to those handles; files
are created exclusively relative to the retained final directory. Directory
identities are checked before and after writes, so pathname replacement is a
refusal rather than a redirected write. There is no pathname-based write fallback.
Input reads use retained directory descriptors, reject symlinks and nonregular
files, and bound compressed and expanded sizes. Unsupported race-safe local read
or write primitives are refused. Numeric values are checked in memory but never printed or
included in the diagnostic.

| Exit / status | Meaning |
|---|---|
| 0 / `CACHE_EVIDENCE_VERIFIED_SCIENTIFIC_ADMISSION_BLOCKED` | All requested operational byte/schema/grid checks passed; scientific admission remains blocked. |
| 2 / `CACHE_EVIDENCE_INVALID_SCIENTIFIC_ADMISSION_BLOCKED` | One or more cache, source, schema, clock or grid checks failed; sanitized per-scope codes are retained. |
| 2 / `AUDIT_REFUSED` | The plan, source preparation, input path, output destination or command input could not be admitted. |

The [standalone workflow](../.github/workflows/aura-cache-admission.yml) runs the
offline tests, fetches only the pinned public manifests, restores the exact cache
read-only, and retains only `summary.json`. Cache failure remains a failed step;
the audit still attempts to write a structured refusal. There is no scheduler,
provider-secret injection, collector invocation, research trial, cache save,
repository writeback, dataset export, or broker operation.

## Verification and later integration

```bash
python -m pytest tests/test_aura_cache_admission.py -q -p no:cacheprovider
```

The synthetic tests exercise full 312-position coverage, exact-key and hash
refusals, duplicate JSON keys/timestamps, missing and malformed rows, nonfinite
and oversized values, bounded gzip expansion, file/directory/root symlinks,
sub-microsecond receipt rounding, public-source identity, redacted subprocess
output, and the workflow's restore-only restrictions. They do not prove that the
real provider cache still exists. A hosted artifact from the exact reviewed source
must supply that evidence.

If the three scientific blockers are later resolved through authoritative source
evidence and the governing study contract, a separate reviewed adapter can map the
qualified records into the native observation schema. That change must include its
own exact transformation, original timestamp semantics, independently enrolled
partition, and failure evidence. This auditor intentionally supplies no promotion
switch and no native scientific receipt.

Sources: [pinned collector](https://github.com/reppiks490/Icarus-engine/blob/53bcfada0c7a4b460ae97d6124b56c641161de24/cl_lab/feeds/external_data_fabric.py),
[pinned outcome manifest](https://github.com/reppiks490/Icarus-engine/blob/78b48d488aa9b423214850dbc7cd2fadfd821179/automation_intelligence/cl_lab/external_data_fabric.json),
[Tiingo primary IEX documentation](https://www.tiingo.com/documentation/iex),
[GitHub cache scope and restore rules](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching),
and the exact feature/run/job identities in the committed plan.
