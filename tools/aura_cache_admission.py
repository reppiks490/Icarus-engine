"""Verify retained AURA input evidence without exporting labels or running science.

The audit command performs local, bounded reads only. The separate prepare command
downloads five pinned public GitHub manifests, never provider data or credentials.
An operationally valid audit deliberately leaves scientific admission blocked.
"""
from __future__ import annotations

import argparse
import calendar
from contextlib import contextmanager
import datetime as dt
from fractions import Fraction
import gzip
import hashlib
import http.client
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import urllib.request
import zlib

SCHEMA = "icarus-aura-cache-admission-audit-v1"
PLAN_SCHEMA = "icarus-aura-cache-admission-plan-v1"
REPOSITORY = "reppiks490/Icarus-engine"
MANIFEST_PATH = "automation_intelligence/cl_lab/external_data_fabric.json"
SYMBOLS = ["QQQ", "SPY", "NVDA", "AAPL", "MSFT", "AVGO"]
DATES = ["2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"]
MAX_MANIFEST_BYTES = 1_048_576
MAX_COMPRESSED_BYTES = 2_097_152
MAX_EXPANDED_BYTES = 8_388_608
MAX_ROWS = 8192
BLOCKERS = [
    "NO_GOVERNING_DEVELOPMENT_ENROLLMENT",
    "IEX_INTERVAL_BOUNDARY_UNVERIFIED",
    "HISTORICAL_RECEIVER_MAPPING_UNAPPROVED",
]
AUTHORITY = {
    "ready_for_native_worker": False,
    "scientific_evaluation_performed": False,
    "dataset_enrolled": False,
    "labels_exported": False,
    "temporal_witness_validated": False,
    "execution_authorized": False,
    "production_decision_authorized": False,
    "provider_data_requests": 0,
    "raw_values_published": False,
}


class AuditError(ValueError):
    """A fixed, redacted diagnostic code; never a provider payload."""


def _require(condition, code):
    if not condition:
        raise AuditError(code)


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _blob_sha1(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()


def _object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise AuditError("NONFINITE_JSON_VALUE")


def _json(raw):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                          parse_constant=_invalid_constant)
    except AuditError:
        raise
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise AuditError("MALFORMED_JSON") from exc


def _epoch(value):
    """Parse an exact UTC instant without truncating sub-microsecond receipts."""
    _require(isinstance(value, str), "INVALID_UTC_TIMESTAMP")
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(?:Z|\+00:00)", value)
    _require(match is not None, "INVALID_UTC_TIMESTAMP")
    try:
        whole = dt.datetime.strptime(match[1], "%Y-%m-%dT%H:%M:%S")
    except ValueError as exc:
        raise AuditError("INVALID_UTC_TIMESTAMP") from exc
    fraction = match[2] or "0"
    return Fraction(calendar.timegm(whole.timetuple())) + Fraction(int(fraction), 10 ** len(fraction))


def _ceil_epoch(value):
    return math.ceil(_epoch(value))


def _utc_second(value):
    return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _positive_int(value, code):
    _require(type(value) is int and 0 < value < 2 ** 63, code)
    return value


def _finite(value):
    _require(type(value) in (int, float), "INVALID_NUMERIC_FIELD")
    try:
        _require(math.isfinite(value), "INVALID_NUMERIC_FIELD")
    except OverflowError as exc:
        raise AuditError("INVALID_NUMERIC_FIELD") from exc
    return value


def _digest(value, length):
    _require(isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{length}}}", value) is not None,
             "INVALID_SOURCE_IDENTITY")


def _validate_plan(plan):
    _require(isinstance(plan, dict), "INVALID_PLAN")
    _require(set(plan) == {"schema_version", "case_id", "repository", "manifest_path", "symbols",
                          "feature_field", "cache_key", "feature_snapshots", "outcome_snapshot",
                          "prior_restore", "grid", "provenance", "admission"}, "INVALID_PLAN")
    _require(plan["schema_version"] == PLAN_SCHEMA and plan["case_id"] == "aura-iex-cache-20261209",
             "INVALID_PLAN")
    _require(plan["repository"] == REPOSITORY and plan["manifest_path"] == MANIFEST_PATH,
             "UNSUPPORTED_SOURCE")
    _require(plan["symbols"] == SYMBOLS and plan["feature_field"] == "realized_vol_20d_pct",
             "UNFROZEN_UNIVERSE_OR_FEATURE")
    _require(plan["grid"] == {"dates": DATES, "start_utc": "14:30:00Z", "end_utc": "15:30:00Z",
                              "step_seconds": 300, "embargo_seconds": 3600,
                              "meaning": "literal_timestamp_labels_only"}, "UNFROZEN_TIMESTAMP_GRID")
    _require(plan["admission"] == {"development_authority": "unverified",
                                   "interval_boundary_semantics": "unverified",
                                   "historical_receiver_mapping": "unapproved",
                                   "dataset_partition": "unassigned"}, "UNAUTHORIZED_ADMISSION_CHANGE")
    features = plan["feature_snapshots"]
    _require(isinstance(features, list) and len(features) == 4, "INVALID_SNAPSHOT_COUNT")
    common = {"commit", "git_blob_sha1", "producer_revision", "run_id", "job_id", "generated_at",
              "completed_at", "cache_saved_at", "pushed_at"}
    records = [*features, plan["outcome_snapshot"]]
    commits = set()
    for index, record in enumerate(records):
        _require(isinstance(record, dict) and set(record) == (common | {"decision_at"} if index < 4 else common),
                 "INVALID_SNAPSHOT_RECORD")
        for name in ("commit", "git_blob_sha1", "producer_revision"):
            _digest(record[name], 40)
        _require(record["commit"] not in commits, "DUPLICATE_SNAPSHOT")
        commits.add(record["commit"])
        _positive_int(record["run_id"], "INVALID_RUN_ID")
        _positive_int(record["job_id"], "INVALID_JOB_ID")
        clocks = [_epoch(record[k]) for k in ("generated_at", "completed_at", "cache_saved_at", "pushed_at")]
        _require(clocks == sorted(clocks), "INVALID_PERSISTENCE_CLOCK_ORDER")
        if index < 4:
            _require(record["decision_at"] == DATES[index] + "T14:30:00Z", "UNFROZEN_DECISION_GRID")
            _require(_ceil_epoch(record["pushed_at"]) <= _epoch(record["decision_at"]),
                     "FEATURE_PERSISTED_AFTER_DECISION")
    _require(plan["cache_key"] == f"external-data-{records[-1]['run_id']}", "CACHE_SOURCE_IDENTITY_MISMATCH")
    prior = plan["prior_restore"]
    _require(isinstance(prior, dict) and set(prior) == {"run_id", "job_id", "completed_at", "bytes"},
             "INVALID_RESTORE_PROVENANCE")
    for name in ("run_id", "job_id", "bytes"):
        _positive_int(prior[name], "INVALID_RESTORE_PROVENANCE")
    _require(_epoch(prior["completed_at"]) >= _epoch(records[-1]["cache_saved_at"]),
             "INVALID_RESTORE_PROVENANCE")
    provenance = plan["provenance"]
    _require(isinstance(provenance, dict) and set(provenance) == {"collector_git_blob_sha1", "workflow_git_blob_sha1",
                                                               "native_consumer_commit", "receiver"}, "INVALID_PROVENANCE")
    for name in ("collector_git_blob_sha1", "workflow_git_blob_sha1", "native_consumer_commit"):
        _digest(provenance[name], 40)
    _require(provenance["receiver"] == "Engine GitHub-native evidence storage", "UNSUPPORTED_RECEIVER")
    return plan


def _read_bounded(root, parts, limit):
    """Read through retained directory descriptors; refuse link/path substitution."""
    _require(parts and all(isinstance(p, str) and p not in ("", ".", "..") and
                           "/" not in p and "\\" not in p for p in parts), "INVALID_RELATIVE_PATH")
    _require(os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"),
             "RACE_SAFE_LOCAL_READ_UNAVAILABLE")
    descriptors = []
    try:
        descriptors.append(os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))
        for part in parts[:-1]:
            descriptors.append(os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                       dir_fd=descriptors[-1]))
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptors[-1])
        descriptors.append(fd)
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode), "NOT_A_REGULAR_FILE")
        _require(info.st_size <= limit, "INPUT_TOO_LARGE")
        chunks = []
        remaining = limit + 1
        while remaining:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        _require(len(raw) <= limit, "INPUT_TOO_LARGE")
        return raw
    except AuditError:
        raise
    except OSError as exc:
        raise AuditError("INPUT_UNAVAILABLE_OR_UNSAFE") from exc
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


@contextmanager
def _write_directory(directory, *, new_leaf=False):
    """Create and write only relative to retained, non-symlink directory handles."""
    _require(os.open in os.supports_dir_fd and os.mkdir in os.supports_dir_fd and
             os.stat in os.supports_dir_fd and os.stat in os.supports_follow_symlinks and
             hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"),
             "RACE_SAFE_LOCAL_WRITE_UNAVAILABLE")
    directory = Path(directory)
    parts = directory.parts[1:]
    _require(directory.is_absolute() and 0 < len(parts) <= 64 and
             all(p not in ("", ".", "..") for p in parts), "INVALID_OUTPUT_DIRECTORY")
    descriptors = []
    links = []
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def verify_chain():
        try:
            for parent, name, child in links:
                current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                opened = os.fstat(child)
                _require(stat.S_ISDIR(current.st_mode) and
                         (current.st_dev, current.st_ino) == (opened.st_dev, opened.st_ino),
                         "OUTPUT_DIRECTORY_CHANGED")
        except OSError as exc:
            raise AuditError("OUTPUT_DIRECTORY_CHANGED") from exc

    def write_new(name, raw):
        _require(isinstance(name, str) and name not in ("", ".", "..") and
                 "/" not in name and "\\" not in name, "INVALID_OUTPUT_FILENAME")
        _require(isinstance(raw, bytes) and len(raw) <= MAX_MANIFEST_BYTES, "OUTPUT_TOO_LARGE")
        verify_chain()
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=descriptors[-1])
        try:
            _require(stat.S_ISREG(os.fstat(fd).st_mode), "OUTPUT_NOT_REGULAR")
            verify_chain()
            offset = 0
            while offset < len(raw):
                written = os.write(fd, raw[offset:])
                _require(written > 0, "OUTPUT_WRITE_FAILED")
                offset += written
            os.fsync(fd)
            verify_chain()
        finally:
            os.close(fd)

    try:
        descriptors.append(os.open(directory.anchor, flags))
        for index, part in enumerate(parts):
            parent = descriptors[-1]
            if new_leaf and index == len(parts) - 1:
                os.mkdir(part, 0o700, dir_fd=parent)
                child = os.open(part, flags, dir_fd=parent)
            else:
                try:
                    child = os.open(part, flags, dir_fd=parent)
                except FileNotFoundError:
                    os.mkdir(part, 0o700, dir_fd=parent)
                    child = os.open(part, flags, dir_fd=parent)
            descriptors.append(child)
            links.append((parent, part, child))
            verify_chain()
        yield write_new
        verify_chain()
    except OSError as exc:
        raise AuditError("OUTPUT_DIRECTORY_UNAVAILABLE_OR_UNSAFE") from exc
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def _snapshot(root, record):
    raw = _read_bounded(root, [record["commit"] + ".json"], MAX_MANIFEST_BYTES)
    _require(_blob_sha1(raw) == record["git_blob_sha1"], "MANIFEST_BLOB_MISMATCH")
    data = _json(raw)
    _require(isinstance(data, dict), "MALFORMED_MANIFEST")
    _require(_epoch(data.get("generated_at")) == _epoch(record["generated_at"]), "MANIFEST_CLOCK_MISMATCH")
    return data, _sha256(raw)


def _dataset(manifest, kind):
    try:
        section = manifest["providers"]["tiingo"]["datasets"][kind]
        _require(section["status"] == "ok" and isinstance(section["symbols"], dict), "MANIFEST_DATASET_UNAVAILABLE")
        return section["symbols"]
    except (KeyError, TypeError) as exc:
        raise AuditError("MALFORMED_MANIFEST") from exc


def _grid():
    return [int(_epoch(day + "T14:30:00Z")) + step * 300 for day in DATES for step in range(13)]


def _cache_rows(root, symbol, expected):
    _require(isinstance(expected, dict), "MALFORMED_CACHE_CONTRACT")
    try:
        meta = expected["cache"]
        digest, size = meta["sha256"], meta["bytes"]
        _digest(digest, 64)
        _positive_int(size, "INVALID_CACHE_SIZE")
        count = _positive_int(expected["bars"], "INVALID_CACHE_ROW_COUNT")
    except (KeyError, TypeError) as exc:
        raise AuditError("MALFORMED_CACHE_CONTRACT") from exc
    _require(size <= MAX_COMPRESSED_BYTES and count <= MAX_ROWS, "INPUT_TOO_LARGE")
    raw = _read_bounded(root, ["tiingo", "iex", symbol + ".json.gz"], MAX_COMPRESSED_BYTES)
    _require(len(raw) == size and _sha256(raw) == digest, "COMPRESSED_CACHE_IDENTITY_MISMATCH")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            expanded = stream.read(MAX_EXPANDED_BYTES + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise AuditError("MALFORMED_GZIP") from exc
    _require(len(expanded) <= MAX_EXPANDED_BYTES, "EXPANDED_INPUT_TOO_LARGE")
    rows = _json(expanded)
    _require(isinstance(rows, list) and 0 < len(rows) <= MAX_ROWS and len(rows) == count,
             "CACHE_ROW_COUNT_MISMATCH")
    stamps = []
    for row in rows:
        _require(isinstance(row, dict) and set(row) == {"date", "open", "high", "low", "close", "volume"},
                 "UNEXPECTED_CACHE_ROW_SCHEMA")
        for field in ("open", "high", "low", "close", "volume"):
            _finite(row[field])
        stamp = _epoch(row["date"])
        _require(stamp.denominator == 1 and int(stamp) % 300 == 0, "INVALID_FIVE_MINUTE_TIMESTAMP")
        stamps.append(int(stamp))
    _require(len(set(stamps)) == len(stamps), "DUPLICATE_CACHE_TIMESTAMP")
    _require(stamps == sorted(stamps), "UNORDERED_CACHE_TIMESTAMPS")
    try:
        _require(stamps[0] == _epoch(expected["first"]) and stamps[-1] == _epoch(expected["last"]),
                 "CACHE_RANGE_MISMATCH")
    except KeyError as exc:
        raise AuditError("MALFORMED_CACHE_CONTRACT") from exc
    missing = sorted(set(_grid()) - set(stamps))
    return {
        "symbol": symbol, "relative_path": f"tiingo/iex/{symbol}.json.gz",
        "compressed_sha256": digest, "compressed_bytes": size,
        "expanded_bytes": len(expanded), "row_count": len(rows),
        "first_timestamp": _utc_second(stamps[0]), "last_timestamp": _utc_second(stamps[-1]),
        "required_timestamp_count": len(_grid()), "present_required_timestamp_count": len(_grid()) - len(missing),
        "missing_timestamps": [_utc_second(x) for x in missing],
        "row_schema_verified": True, "finite_numeric_fields_verified": True,
        "interval_boundary_semantics": "unverified",
    }


def audit(plan, snapshot_root, cache_root, *, cache_hit, matched_key):
    """Return sanitized evidence diagnostics; success never means science admission."""
    _validate_plan(plan)
    report = {
        "schema_version": SCHEMA, "case_id": plan["case_id"], **AUTHORITY,
        "observed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "plan_sha256": _sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode("utf-8")),
        "cache_key": plan["cache_key"], "exact_cache_hit": cache_hit is True and matched_key == plan["cache_key"],
        "scientific_admission_blockers": BLOCKERS.copy(), "dataset_partition": "unassigned",
        "receiver": plan["provenance"]["receiver"], "historical_job_logs_rechecked": False,
        "clock_basis": "reviewed Actions-log upper bounds; GitHub receiver, not historical AURA-process receipt",
        "feature_snapshots": [], "cache_files": [], "errors": [],
        "source_provenance": plan["provenance"], "prior_restore": plan["prior_restore"],
        "source_repository": REPOSITORY, "manifest_path": MANIFEST_PATH,
    }
    for index, record in enumerate(plan["feature_snapshots"]):
        group = f"G{index + 1}"
        try:
            data, digest = _snapshot(snapshot_root, record)
            symbols = _dataset(data, "eod")
            values = []
            for symbol in SYMBOLS:
                _require(symbol in symbols and isinstance(symbols[symbol], dict), "FEATURE_SYMBOL_MISSING")
                item = symbols[symbol]
                _require(plan["feature_field"] in item, "FEATURE_FIELD_MISSING")
                values.append(_finite(item[plan["feature_field"]]))
                _require(_epoch(item.get("last")) <= _epoch(record["generated_at"]), "FEATURE_PERIOD_AFTER_COLLECTION")
            _require(len(set(values)) == len(SYMBOLS), "FEATURE_VALUES_NOT_DISTINCT")
            report["feature_snapshots"].append({
                "group": group, "commit": record["commit"], "git_blob_sha1": record["git_blob_sha1"],
                "manifest_sha256": digest, "producer_revision": record["producer_revision"],
                "run_id": record["run_id"], "job_id": record["job_id"],
                "recorded_completed_at": record["completed_at"], "recorded_pushed_at": record["pushed_at"],
                "completed_by_utc_second": _utc_second(_ceil_epoch(record["completed_at"])),
                "github_receiver_had_snapshot_by_utc_second": _utc_second(_ceil_epoch(record["pushed_at"])),
                "proposed_decision_at": record["decision_at"], "persistence_precedes_proposed_decision": True,
                "finite_feature_count": len(values), "distinct_feature_count": len(set(values)),
                "feature_values_published": False,
            })
        except AuditError as exc:
            report["errors"].append({"scope": group, "code": str(exc)})
    outcome = plan["outcome_snapshot"]
    try:
        data, digest = _snapshot(snapshot_root, outcome)
        expected = _dataset(data, "iex_5m")
        report["outcome_manifest"] = {
            **outcome, "manifest_sha256": digest,
            "github_cache_persisted_by_utc_second": _utc_second(_ceil_epoch(outcome["cache_saved_at"])),
            "github_manifest_persisted_by_utc_second": _utc_second(_ceil_epoch(outcome["pushed_at"])),
        }
        _require(report["exact_cache_hit"], "EXACT_CACHE_RESTORE_NOT_PROVED")
        for symbol in SYMBOLS:
            try:
                _require(symbol in expected, "CACHE_SYMBOL_MISSING")
                result = _cache_rows(cache_root, symbol, expected[symbol])
                report["cache_files"].append(result)
                if result["missing_timestamps"]:
                    report["errors"].append({"scope": symbol, "code": "REQUIRED_TIMESTAMP_GRID_INCOMPLETE"})
            except AuditError as exc:
                report["errors"].append({"scope": symbol, "code": str(exc)})
    except AuditError as exc:
        report["errors"].append({"scope": "outcome", "code": str(exc)})
    report["evidence_verified"] = not report["errors"]
    report["status"] = ("CACHE_EVIDENCE_VERIFIED_SCIENTIFIC_ADMISSION_BLOCKED" if report["evidence_verified"]
                        else "CACHE_EVIDENCE_INVALID_SCIENTIFIC_ADMISSION_BLOCKED")
    report["observed_cache_row_count"] = sum(x["row_count"] for x in report["cache_files"])
    report["required_timestamp_count"] = len(_grid()) * len(SYMBOLS)
    report["present_required_timestamp_count"] = sum(x["present_required_timestamp_count"] for x in report["cache_files"])
    return report


def prepare_snapshots(plan, destination, *, cache_root=Path(".external_data_cache")):
    """Fetch only the five fixed public GitHub source blobs, with bounded reads."""
    _validate_plan(plan)
    destination = Path(destination)
    _require(not destination.exists() and not destination.is_symlink(), "SNAPSHOT_DESTINATION_EXISTS")
    target = destination.resolve()
    _require(all(not target.is_relative_to(root) for root in
                 (cache_root.resolve(), Path(__file__).resolve().parents[1])), "SNAPSHOT_TARGET_OVERLAPS_INPUT")
    with _write_directory(target, new_leaf=True) as write_new:
        for record in [*plan["feature_snapshots"], plan["outcome_snapshot"]]:
            url = f"https://raw.githubusercontent.com/{REPOSITORY}/{record['commit']}/{MANIFEST_PATH}"
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "icarus-aura-source-admission/1"})
                with urllib.request.urlopen(request, timeout=30) as response:
                    _require(response.geturl() == url, "UNEXPECTED_SOURCE_REDIRECT")
                    raw = response.read(MAX_MANIFEST_BYTES + 1)
            except AuditError:
                raise
            except (OSError, ValueError, http.client.HTTPException) as exc:
                raise AuditError("PINNED_PUBLIC_SOURCE_UNAVAILABLE") from exc
            _require(len(raw) <= MAX_MANIFEST_BYTES, "INPUT_TOO_LARGE")
            _require(_blob_sha1(raw) == record["git_blob_sha1"], "MANIFEST_BLOB_MISMATCH")
            write_new(record["commit"] + ".json", raw)


def _identity():
    root = Path(__file__).resolve().parents[1]
    raw = Path(__file__).read_bytes()
    result = {"module_sha256": _sha256(raw), "source_commit": None, "matches_committed_module": False}
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True, encoding="utf-8", timeout=5).stdout.strip()
        committed = subprocess.run(["git", "-C", str(root), "show", f"{head}:tools/aura_cache_admission.py"],
                                   check=True, capture_output=True, timeout=5).stdout
        result.update(source_commit=head, matches_committed_module=committed == raw)
    except (OSError, subprocess.SubprocessError):
        result["identity_reason"] = "COMMITTED_IMPLEMENTATION_UNAVAILABLE"
    return result


def _report_destination(path, plan, snapshots, cache):
    """A new report may never modify an input tree or implementation checkout."""
    _require(not path.exists() and not path.is_symlink(), "REPORT_TARGET_ALREADY_EXISTS")
    target = path.resolve()
    roots = (Path(__file__).resolve().parents[1], snapshots.resolve(), cache.resolve())
    _require(target != plan.resolve() and all(not target.is_relative_to(root) for root in roots),
             "REPORT_TARGET_OVERLAPS_INPUT")
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare-snapshots", "audit"))
    parser.add_argument("--plan", type=Path, default=Path("config/aura_cache_admission_v1.json"))
    parser.add_argument("--snapshots", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path(".external_data_cache"))
    parser.add_argument("--cache-hit", choices=("true", "false"), default="false")
    parser.add_argument("--matched-key", default="")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    code = 0
    output_path = None
    try:
        if args.output:
            output_path = _report_destination(args.output, args.plan, args.snapshots, args.cache)
        plan_raw = _read_bounded(args.plan.parent, [args.plan.name], MAX_MANIFEST_BYTES)
        plan = _validate_plan(_json(plan_raw))
        if args.command == "prepare-snapshots":
            prepare_snapshots(plan, args.snapshots, cache_root=args.cache)
            result = {"schema_version": SCHEMA, "status": "PINNED_PUBLIC_SNAPSHOTS_PREPARED",
                      "snapshot_count": 5, **AUTHORITY}
        else:
            result = audit(plan, args.snapshots, args.cache,
                           cache_hit=args.cache_hit == "true", matched_key=args.matched_key)
            result["plan_file_sha256"] = _sha256(plan_raw)
            result["implementation"] = _identity()
            if not result["implementation"]["matches_committed_module"]:
                result["errors"].append({"scope": "implementation", "code": "UNQUALIFIED_IMPLEMENTATION"})
                result["evidence_verified"] = False
                result["status"] = "CACHE_EVIDENCE_INVALID_SCIENTIFIC_ADMISSION_BLOCKED"
            code = 0 if result["evidence_verified"] else 2
    except AuditError as exc:
        result = {"schema_version": SCHEMA, "status": "AUDIT_REFUSED", "error_code": str(exc), **AUTHORITY}
        code = 2
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        result = {"schema_version": SCHEMA, "status": "AUDIT_REFUSED", "error_code": "INVALID_INPUT_OR_IO",
                  "error_class": type(exc).__name__, **AUTHORITY}
        code = 2
    output = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if output_path:
        try:
            _report_destination(args.output, args.plan, args.snapshots, args.cache)
            with _write_directory(output_path.parent) as write_new:
                write_new(output_path.name, output.encode("utf-8"))
        except (OSError, AuditError):
            print(json.dumps({"schema_version": SCHEMA, "status": "AUDIT_REFUSED",
                              "error_code": "REPORT_OUTPUT_UNAVAILABLE", **AUTHORITY}))
            return 2
    print(output, end="")
    return code


if __name__ == "__main__":
    sys.exit(main())
