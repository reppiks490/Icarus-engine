"""Offline integration tests for the pinned event-envelope comparison CLI."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools import compare_event_contracts as cmp


class EventComparisonTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.root = self.repo / cmp.INTERFACE
        (self.root / "events").mkdir(parents=True)
        self.prod = {"required_fields": ["source", "summary"], "required_categories": ["AUDIT"]}
        self.cons = {"accepted_sources": ["FLOW"], "accepted_categories": ["AUDIT"],
                     "event_schema": "v1", "event_validation": {"legacy_relaxed_blob_shas": []}}
        self.event = {"source": "OTHER", "summary": "fixture", "category": "AUDIT",
                      "execution_authorized": False, "schema_version": "v1"}
        self.write("contract.json", self.prod)
        self.write("icarus_consumer_contract.json", self.cons)
        self.write("events/a.json", self.event)
        self.old = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args]).decode().strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture update")
        return self.git("rev-parse", "HEAD")

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value), encoding="utf-8")

    def compare(self, names, *, after=None, corpus=None):
        return cmp.compare(self.repo, self.old, after or self.old, corpus or self.old, names)

    def test_new_source_eligibility_only(self):
        self.cons["accepted_sources"].append("OTHER")
        self.write("icarus_consumer_contract.json", self.cons)
        new = self.commit()
        row = self.compare(["a.json"], after=new)["events"][0]
        self.assertEqual(row["before"]["structural_findings"], [])
        self.assertEqual(row["after"]["structural_findings"], [])
        self.assertEqual(row["before"]["consumer_findings"], ["SOURCE_UNLISTED"])
        self.assertTrue(row["after"]["eligible"])
        self.assertEqual(row["comparison"], "changed")

    def test_source_attribution_and_producer_fields(self):
        self.write("events/blank.json", {**self.event, "source": " "})
        self.write("events/missing.json", {})
        rows = self.compare(["blank.json", "missing.json"], corpus=self.commit())["events"]
        self.assertEqual(rows[0]["after"]["attribution"], "missing")
        self.assertIn("SOURCE_MISSING", rows[0]["after"]["consumer_findings"])
        self.assertEqual(rows[1]["after"]["structural_findings"],
                         ["MISSING_FIELD:source", "MISSING_FIELD:summary"])

    def test_legacy_exception_requires_exact_bytes(self):
        event = {**self.event, "source": "FLOW"}
        del event["summary"]
        self.write("events/legacy.json", event)
        raw = (self.root / "events/legacy.json").read_bytes()
        sha = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
        self.cons["event_validation"]["legacy_relaxed_blob_shas"] = [sha]
        self.write("icarus_consumer_contract.json", self.cons)
        (self.root / "events/reformatted.json").write_bytes(raw + b"\n")
        pin = self.commit()
        rows = self.compare(["legacy.json", "reformatted.json"], after=pin, corpus=pin)["events"]
        self.assertTrue(rows[0]["after"]["eligible"])
        self.assertEqual(rows[0]["after"]["exempt_missing_fields"], ["summary"])
        self.assertFalse(rows[1]["after"]["eligible"])

    def test_malformed_contract_preserves_other_side(self):
        self.write("contract.json", [])
        report = self.compare(["a.json"], after=self.commit())
        self.assertEqual(report["after"]["unavailable"], "CONTRACT_NOT_OBJECT:producer")
        self.assertEqual(report["counts"]["unavailable"], 1)
        self.assertIsNotNone(report["events"][0]["before"])
        self.assertIsNone(report["events"][0]["after"])

    def test_paths_size_and_reconciliation(self):
        (self.root / "events/large.json").write_bytes(b"x" * (cmp.MAX_BYTES + 1))
        (self.root / "events/invalid.json").write_bytes(b"{")
        self.write("events/array.json", [])
        pin = self.commit()
        names = ["absent.json", "array.json", "invalid.json", "large.json", "a.json"]
        report = self.compare(names, corpus=pin)
        self.assertEqual(report, self.compare(list(reversed(names)), corpus=pin))
        self.assertEqual(report["counts"], {"unavailable": 4, "unchanged": 1, "changed": 0})
        self.assertEqual(sum(report["counts"].values()), report["selected"])
        reasons = {r["name"]: r["input_error"] for r in report["events"]}
        self.assertEqual(reasons["array.json"], "EVENT_NOT_OBJECT")
        self.assertEqual(reasons["large.json"], "BLOB_SIZE_LIMIT")
        self.assertEqual(reasons["invalid.json"], "INVALID_EVENT_JSON")
        self.assertEqual(reasons["absent.json"], "OBJECT_UNAVAILABLE")
        for invalid in (["../a.json"], [], ["a.json", "a.json"]):
            with self.assertRaises(ValueError):
                self.compare(invalid)

    def test_cli_reads_pins_even_with_dirty_worktree(self):
        self.write("events/a.json", [])
        script = Path(cmp.__file__)
        args = [sys.executable, str(script), "--repo", str(self.repo),
                "--before", self.old, "--after", self.old, "--corpus", self.old]
        result = subprocess.run(args + ["a.json"], capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["counts"]["unchanged"], 1)
        result = subprocess.run(args + ["missing.json"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["counts"]["unavailable"], 1)
        with self.assertRaises(ValueError):
            cmp.compare(self.repo, "HEAD", self.old, self.old, ["a.json"])
