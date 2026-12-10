"""Synthetic contracts for the cache-only admission auditor; no vendor rows."""
from __future__ import annotations

from copy import deepcopy
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest

from tools import aura_cache_admission as admission

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "config/aura_cache_admission_v1.json"
SENTINEL_PRICE = 918273.125


def _bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


@pytest.fixture
def case(tmp_path):
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    snapshots = tmp_path / "snapshots"
    cache = tmp_path / "cache"
    snapshots.mkdir()
    (cache / "tiingo" / "iex").mkdir(parents=True)
    rows = [{"date": admission._utc_second(stamp), "open": SENTINEL_PRICE,
             "high": SENTINEL_PRICE + 1, "low": SENTINEL_PRICE - 1,
             "close": SENTINEL_PRICE, "volume": 1726354} for stamp in admission._grid()]
    expected = {}
    for symbol in admission.SYMBOLS:
        raw = gzip.compress(_bytes(rows), mtime=0)
        (cache / "tiingo" / "iex" / f"{symbol}.json.gz").write_bytes(raw)
        expected[symbol] = {"bars": len(rows), "first": rows[0]["date"], "last": rows[-1]["date"],
                            "cache": {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}}
    for record in plan["feature_snapshots"]:
        symbols = {symbol: {"realized_vol_20d_pct": 473829.25 + index,
                            "last": record["generated_at"][:10] + "T00:00:00Z"}
                   for index, symbol in enumerate(admission.SYMBOLS)}
        manifest = {"generated_at": record["generated_at"],
                    "providers": {"tiingo": {"datasets": {"eod": {"status": "ok", "symbols": symbols}}}}}
        raw = _bytes(manifest)
        record["git_blob_sha1"] = _blob(raw)
        (snapshots / (record["commit"] + ".json")).write_bytes(raw)
    outcome = plan["outcome_snapshot"]
    manifest = {"generated_at": outcome["generated_at"],
                "providers": {"tiingo": {"datasets": {"iex_5m": {"status": "ok", "symbols": expected}}}}}
    raw = _bytes(manifest)
    outcome["git_blob_sha1"] = _blob(raw)
    (snapshots / (outcome["commit"] + ".json")).write_bytes(raw)
    return plan, snapshots, cache, rows


def _run(case, **overrides):
    plan, snapshots, cache, _ = case
    return admission.audit(plan, snapshots, cache, cache_hit=overrides.get("cache_hit", True),
                           matched_key=overrides.get("matched_key", plan["cache_key"]))


def _replace_cache(case, symbol, rows=None, raw=None):
    plan, snapshots, cache, _ = case
    if raw is None:
        raw = gzip.compress(_bytes(rows), mtime=0)
    (cache / "tiingo" / "iex" / f"{symbol}.json.gz").write_bytes(raw)
    record = plan["outcome_snapshot"]
    path = snapshots / (record["commit"] + ".json")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    spec = manifest["providers"]["tiingo"]["datasets"]["iex_5m"]["symbols"][symbol]
    spec["cache"] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    if isinstance(rows, list):
        spec.update(bars=len(rows), first=rows[0]["date"], last=rows[-1]["date"])
    encoded = _bytes(manifest)
    path.write_bytes(encoded)
    record["git_blob_sha1"] = _blob(encoded)


def test_actual_bytes_and_312_timestamp_positions_are_verified_without_science(case):
    result = _run(case)
    assert result["evidence_verified"] is True
    assert result["status"] == "CACHE_EVIDENCE_VERIFIED_SCIENTIFIC_ADMISSION_BLOCKED"
    assert result["required_timestamp_count"] == result["present_required_timestamp_count"] == 312
    assert len(result["feature_snapshots"]) == 4
    assert len(result["cache_files"]) == 6
    assert all(x["finite_feature_count"] == x["distinct_feature_count"] == 6 for x in result["feature_snapshots"])
    assert result["scientific_admission_blockers"] == admission.BLOCKERS
    assert result["historical_job_logs_rechecked"] is False
    for key, value in admission.AUTHORITY.items():
        assert result[key] == value
    output = json.dumps(result)
    for private_value in (str(SENTINEL_PRICE), "1726354", "473829.25"):
        assert private_value not in output
    assert '"close"' not in output and '"label"' not in output


@pytest.mark.parametrize("cache_hit,matched", [(False, None), (True, "external-data-different"), ("true", None)])
def test_missing_or_nonexact_key_is_not_replaced_with_plausible_files(case, cache_hit, matched):
    result = _run(case, cache_hit=cache_hit, matched_key=matched or case[0]["cache_key"])
    assert not result["evidence_verified"]
    assert result["cache_files"] == []
    assert {"scope": "outcome", "code": "EXACT_CACHE_RESTORE_NOT_PROVED"} in result["errors"]


def test_hash_failure_does_not_decode_or_emit_private_data(case):
    path = case[2] / "tiingo/iex/QQQ.json.gz"
    path.write_bytes(b"do not echo confidential source payload")
    result = _run(case)
    assert {"scope": "QQQ", "code": "COMPRESSED_CACHE_IDENTITY_MISMATCH"} in result["errors"]
    assert "confidential" not in json.dumps(result)


def test_wrong_manifest_bytes_are_rejected(case):
    record = case[0]["feature_snapshots"][0]
    (case[1] / (record["commit"] + ".json")).write_bytes(b"{}")
    result = _run(case)
    assert {"scope": "G1", "code": "MANIFEST_BLOB_MISMATCH"} in result["errors"]


@pytest.mark.parametrize("change,code", [
    ("duplicate", "DUPLICATE_CACHE_TIMESTAMP"),
    ("reverse", "UNORDERED_CACHE_TIMESTAMPS"),
    ("missing", "REQUIRED_TIMESTAMP_GRID_INCOMPLETE"),
    ("boolean", "INVALID_NUMERIC_FIELD"),
    ("string", "INVALID_NUMERIC_FIELD"),
    ("nonfinite", "NONFINITE_JSON_VALUE"),
    ("overflow", "INVALID_NUMERIC_FIELD"),
    ("extra", "UNEXPECTED_CACHE_ROW_SCHEMA"),
    ("timestamp", "INVALID_FIVE_MINUTE_TIMESTAMP"),
])
def test_malformed_and_incomplete_raw_rows_stay_blocked(case, change, code):
    rows = deepcopy(case[3])
    if change == "duplicate":
        rows[1] = deepcopy(rows[0])
    elif change == "reverse":
        rows[1], rows[2] = rows[2], rows[1]
    elif change == "missing":
        rows.pop(1)
    elif change == "boolean":
        rows[0]["close"] = True
    elif change == "string":
        rows[0]["close"] = "918273.125"
    elif change == "nonfinite":
        rows[0]["close"] = float("nan")
    elif change == "overflow":
        rows[0]["close"] = 10 ** 400
    elif change == "extra":
        rows[0]["unrequested"] = "not published"
    else:
        rows[1]["date"] = "2026-12-03T14:35:00.000000001Z"
    _replace_cache(case, "QQQ", rows=rows)
    result = _run(case)
    assert not result["evidence_verified"]
    assert {"scope": "QQQ", "code": code} in result["errors"]


def test_duplicate_json_keys_are_not_silently_collapsed(case):
    raw = gzip.compress(b'[{"date":"2026-12-03T14:30:00Z","close":1,"close":2}]', mtime=0)
    _replace_cache(case, "QQQ", raw=raw)
    assert {"scope": "QQQ", "code": "DUPLICATE_JSON_KEY"} in _run(case)["errors"]


@pytest.mark.parametrize("raw", [b"not gzip", b"\x1f\x8b\x08\x00" + b"\x00" * 6 + b"\xff" * 50])
def test_corrupt_gzip_is_a_redacted_refusal(case, raw):
    _replace_cache(case, "QQQ", raw=raw)
    assert {"scope": "QQQ", "code": "MALFORMED_GZIP"} in _run(case)["errors"]


def test_expansion_is_bounded_before_json_decoding(case, monkeypatch):
    monkeypatch.setattr(admission, "MAX_EXPANDED_BYTES", 128)
    result = _run(case)
    assert all(x["code"] == "EXPANDED_INPUT_TOO_LARGE" for x in result["errors"])


def test_compressed_read_is_bounded(case, monkeypatch):
    monkeypatch.setattr(admission, "MAX_COMPRESSED_BYTES", 16)
    assert {"scope": "QQQ", "code": "INPUT_TOO_LARGE"} in _run(case)["errors"]


@pytest.mark.parametrize("target", ["root", "directory", "file"])
def test_symlinks_cannot_redirect_cache_reads(case, tmp_path, target):
    cache = case[2]
    if target == "root":
        original = cache.with_name("retained")
        cache.rename(original)
        cache.symlink_to(original, target_is_directory=True)
    elif target == "directory":
        original = cache / "moved"
        (cache / "tiingo").rename(original)
        (cache / "tiingo").symlink_to(original, target_is_directory=True)
    else:
        path = cache / "tiingo/iex/QQQ.json.gz"
        original = tmp_path / "outside.json.gz"
        path.rename(original)
        path.symlink_to(original)
    assert {"scope": "QQQ", "code": "INPUT_UNAVAILABLE_OR_UNSAFE"} in _run(case)["errors"]


def test_relative_path_escape_is_rejected_before_read(tmp_path):
    with pytest.raises(admission.AuditError, match="INVALID_RELATIVE_PATH"):
        admission._read_bounded(tmp_path, ["..", "secret"], 100)


@pytest.mark.parametrize("fraction,expected", [("000000001", 1), ("000000000", 0), ("999999999", 1)])
def test_receipt_rounds_up_even_below_microsecond_resolution(fraction, expected):
    baseline = admission._ceil_epoch("2026-12-02T17:50:42Z")
    assert admission._ceil_epoch("2026-12-02T17:50:42." + fraction + "Z") == baseline + expected


def test_clocks_cannot_backdate_or_promote_source_generated_at(case):
    plan = case[0]
    record = plan["feature_snapshots"][0]
    record["pushed_at"] = "2026-12-03T14:30:00.000000001Z"
    with pytest.raises(admission.AuditError, match="FEATURE_PERSISTED_AFTER_DECISION"):
        _run(case)


def test_plan_cannot_assign_a_development_partition_or_new_universe(case):
    case[0]["admission"]["dataset_partition"] = "development"
    with pytest.raises(admission.AuditError, match="UNAUTHORIZED_ADMISSION_CHANGE"):
        _run(case)
    case[0]["admission"]["dataset_partition"] = "unassigned"
    case[0]["symbols"].pop()
    with pytest.raises(admission.AuditError, match="UNFROZEN_UNIVERSE_OR_FEATURE"):
        _run(case)


def test_prepare_fetches_only_five_pinned_public_blobs(case, tmp_path, monkeypatch):
    urls = []
    def open_source(request, timeout):
        urls.append(request.full_url)
        assert timeout == 30
        commit = request.full_url.split("/")[5]
        response = io.BytesIO((case[1] / (commit + ".json")).read_bytes())
        response.geturl = lambda: request.full_url
        return response
    monkeypatch.setattr(admission.urllib.request, "urlopen", open_source)
    target = tmp_path / "public"
    admission.prepare_snapshots(case[0], target)
    assert len(urls) == 5
    assert all(url.startswith("https://raw.githubusercontent.com/reppiks490/Icarus-engine/") for url in urls)
    assert len(list(target.glob("*.json"))) == 5
    assert _run((case[0], target, case[2], case[3]))["evidence_verified"]


def test_prepare_refuses_content_mismatch_and_existing_destinations(case, tmp_path, monkeypatch):
    def wrong_source(request, timeout):
        response = io.BytesIO(b"unexpected content")
        response.geturl = lambda: request.full_url
        return response
    monkeypatch.setattr(admission.urllib.request, "urlopen", wrong_source)
    target = tmp_path / "public"
    with pytest.raises(admission.AuditError, match="MANIFEST_BLOB_MISMATCH"):
        admission.prepare_snapshots(case[0], target)
    assert list(target.iterdir()) == []
    with pytest.raises(admission.AuditError, match="SNAPSHOT_DESTINATION_EXISTS"):
        admission.prepare_snapshots(case[0], target)


def test_prepare_cannot_create_new_files_inside_the_cache(case):
    target = case[2] / "public-manifests"
    with pytest.raises(admission.AuditError, match="SNAPSHOT_TARGET_OVERLAPS_INPUT"):
        admission.prepare_snapshots(case[0], target, cache_root=case[2])
    assert not target.exists()


def test_cli_cache_miss_writes_only_structured_refusal_metadata(case, tmp_path):
    plan_path = tmp_path / "case.json"
    plan_path.write_bytes(_bytes(case[0]))
    output = tmp_path / "report.json"
    result = subprocess.run([sys.executable, "-m", "tools.aura_cache_admission", "audit", "--plan", str(plan_path),
                             "--snapshots", str(case[1]), "--cache", str(case[2]), "--output", str(output)],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert result.returncode == 2
    parsed = json.loads(result.stdout)
    assert json.loads(output.read_text(encoding="utf-8")) == parsed
    assert not parsed["ready_for_native_worker"] and not parsed["evidence_verified"]
    assert "Traceback" not in result.stderr
    assert str(SENTINEL_PRICE) not in result.stdout


@pytest.mark.parametrize("destination", ["new_cache_file", "cache_symlink_alias", "existing_snapshot", "plan"])
def test_cli_report_cannot_write_into_any_input_tree(case, tmp_path, destination):
    plan_path = tmp_path / "case.json"
    plan_path.write_bytes(_bytes(case[0]))
    if destination == "new_cache_file":
        output = case[2] / "new-report.json"
    elif destination == "cache_symlink_alias":
        alias = tmp_path / "alias"
        alias.symlink_to(case[2], target_is_directory=True)
        output = alias / "new-report.json"
    elif destination == "existing_snapshot":
        output = next(case[1].glob("*.json"))
    else:
        output = plan_path
    before = {str(p): p.read_bytes() for root in (case[1], case[2]) for p in root.rglob("*") if p.is_file()}
    original_plan = plan_path.read_bytes()
    result = subprocess.run([sys.executable, "-m", "tools.aura_cache_admission", "audit", "--plan", str(plan_path),
                             "--snapshots", str(case[1]), "--cache", str(case[2]), "--output", str(output)],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert result.returncode == 2
    parsed = json.loads(result.stdout)
    assert parsed["error_code"] in {"REPORT_TARGET_OVERLAPS_INPUT", "REPORT_TARGET_ALREADY_EXISTS"}
    assert plan_path.read_bytes() == original_plan
    after = {str(p): p.read_bytes() for root in (case[1], case[2]) for p in root.rglob("*") if p.is_file()}
    assert after == before


def _swap_created_directory_into_cache(monkeypatch, directory, cache):
    """A real pathname replacement immediately after the mkdir system call."""
    original_mkdir = admission.os.mkdir
    triggered = []
    def raced_mkdir(path, mode=0o777, *, dir_fd=None):
        result = original_mkdir(path, mode, dir_fd=dir_fd)
        if Path(path).name == directory.name and not triggered:
            directory.rename(directory.with_name(directory.name + "-original"))
            directory.symlink_to(cache, target_is_directory=True)
            triggered.append(True)
        return result
    monkeypatch.setattr(admission.os, "mkdir", raced_mkdir)
    monkeypatch.setattr(admission.os, "supports_dir_fd", admission.os.supports_dir_fd | {raced_mkdir})
    return triggered


def test_report_write_race_cannot_redirect_a_new_parent_into_cache(case, tmp_path, monkeypatch, capsys):
    plan_path = tmp_path / "case.json"
    plan_path.write_bytes(_bytes(case[0]))
    output = tmp_path / "reports" / "nested" / "summary.json"
    before = {str(p): p.read_bytes() for p in case[2].rglob("*") if p.is_file()}
    triggered = _swap_created_directory_into_cache(monkeypatch, output.parent, case[2])
    code = admission.main(["audit", "--plan", str(plan_path), "--snapshots", str(case[1]),
                           "--cache", str(case[2]), "--cache-hit", "true", "--matched-key", case[0]["cache_key"],
                           "--output", str(output)])
    assert triggered == [True]
    assert code == 2
    result = json.loads(capsys.readouterr().out)
    assert result["error_code"] == "REPORT_OUTPUT_UNAVAILABLE"
    after = {str(p): p.read_bytes() for p in case[2].rglob("*") if p.is_file()}
    assert after == before


def test_snapshot_write_race_cannot_redirect_a_new_directory_into_cache(case, tmp_path, monkeypatch):
    def open_source(request, timeout):
        commit = request.full_url.split("/")[5]
        response = io.BytesIO((case[1] / (commit + ".json")).read_bytes())
        response.geturl = lambda: request.full_url
        return response
    monkeypatch.setattr(admission.urllib.request, "urlopen", open_source)
    destination = tmp_path / "prepared" / "public-manifests"
    before = {str(p): p.read_bytes() for p in case[2].rglob("*") if p.is_file()}
    triggered = _swap_created_directory_into_cache(monkeypatch, destination, case[2])
    with pytest.raises(admission.AuditError):
        admission.prepare_snapshots(case[0], destination, cache_root=case[2])
    assert triggered == [True]
    after = {str(p): p.read_bytes() for p in case[2].rglob("*") if p.is_file()}
    assert after == before


@pytest.mark.parametrize("command", ["audit", "prepare-snapshots"])
def test_open_directory_handle_survives_replacement_before_file_create(case, tmp_path, monkeypatch, capsys, command):
    destination = tmp_path / "retained-output"
    if command == "audit":
        destination.mkdir()
    plan_path = tmp_path / "case.json"
    plan_path.write_bytes(_bytes(case[0]))
    original_open = admission.os.open
    triggered = []
    def raced_open(path, flags, mode=0o777, *, dir_fd=None):
        if flags & admission.os.O_CREAT and not triggered:
            assert dir_fd is not None
            destination.rename(destination.with_name("original-retained-output"))
            destination.symlink_to(case[2], target_is_directory=True)
            triggered.append(True)
        return original_open(path, flags, mode, dir_fd=dir_fd)
    def open_source(request, timeout):
        commit = request.full_url.split("/")[5]
        response = io.BytesIO((case[1] / (commit + ".json")).read_bytes())
        response.geturl = lambda: request.full_url
        return response
    monkeypatch.setattr(admission.os, "open", raced_open)
    monkeypatch.setattr(admission.os, "supports_dir_fd", admission.os.supports_dir_fd | {raced_open})
    monkeypatch.setattr(admission.urllib.request, "urlopen", open_source)
    before = {str(p): p.read_bytes() for p in case[2].rglob("*") if p.is_file()}
    if command == "audit":
        code = admission.main(["audit", "--plan", str(plan_path), "--snapshots", str(case[1]),
                               "--cache", str(case[2]), "--output", str(destination / "summary.json")])
        assert code == 2
        assert json.loads(capsys.readouterr().out)["error_code"] == "REPORT_OUTPUT_UNAVAILABLE"
    else:
        with pytest.raises(admission.AuditError, match="OUTPUT_DIRECTORY_CHANGED"):
            admission.prepare_snapshots(case[0], destination, cache_root=case[2])
    assert triggered == [True]
    after = {str(p): p.read_bytes() for p in case[2].rglob("*") if p.is_file()}
    assert after == before


def test_unsupported_write_platform_refuses_before_directory_creation(case, tmp_path, monkeypatch):
    monkeypatch.setattr(admission.os, "supports_dir_fd", set())
    destination = tmp_path / "new-parent" / "new-output"
    with pytest.raises(admission.AuditError, match="RACE_SAFE_LOCAL_WRITE_UNAVAILABLE"):
        admission.prepare_snapshots(case[0], destination, cache_root=case[2])
    assert not destination.parent.exists()


def test_workflow_has_only_pinned_restore_and_sanitized_outputs():
    workflow = (ROOT / ".github/workflows/aura-cache-admission.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in workflow
    assert "cache-mode: read" in workflow
    assert "actions/cache/restore@0057852bfaa89a56745cba8c7296529d2fc39830" in workflow
    assert "key: external-data-48249409601" in workflow
    assert "fail-on-cache-miss: true" in workflow
    assert "cache-matched-key" in workflow and "cache-hit" in workflow
    assert "path: ${{ runner.temp }}/aura-admission-reports/summary.json" in workflow
    assert "persist-credentials: false" in workflow
    for forbidden in ("secrets.", "actions/cache/save", "restore-keys:", "schedule:", "cl_lab.feeds", "cl_lab.run",
                      "git push", "contents: write", "continue-on-error:"):
        assert forbidden not in workflow
