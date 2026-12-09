import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlencode

from cl_lab.heartbeat_delivery import PACKET_PATH
from tools import replay_heartbeat_delivery as replay


class HeartbeatReplayTest(unittest.TestCase):
    def setUp(self):
        self.head = "a" * 40
        self.base = "/repos/reppiks490/Icarus-engine/commits"
        self.query = {"sha": self.head, "path": PACKET_PATH, "since": "2026-12-07T06:00:00Z",
                      "until": "2026-12-08T06:00:00Z", "per_page": 100, "page": 1}
        self.doc = {"schema": "icarus-heartbeat-transcript-v1",
                    "repository": "reppiks490/Icarus-engine", "observed_at": "2026-12-08T06:00:00Z",
                    "requests": [{"path": self.base + "/main", "status": 200, "body": {"sha": self.head}},
                                 {"path": self.base + "?" + urlencode(self.query), "status": 200, "body": []}]}

    def run_doc(self, doc):
        raw = json.dumps(doc, sort_keys=True).encode()
        return replay.replay(raw, hashlib.sha256(raw).hexdigest())

    def record(self, number, hour):
        return {"sha": f"{number:040x}", "committer": {"id": 41898282},
                "commit": {"message": "federation: heartbeat Icarus peer intelligence [skip ci]",
                           "committer": {"date": f"2026-12-07T{hour:02d}:00:00Z"}}}

    def test_empty_and_missing(self):
        empty = self.run_doc(self.doc)
        self.assertEqual(empty["status"], "OBSERVED")
        self.assertEqual(empty["delivery"]["publications"], 0)
        self.assertEqual(empty["delivery"]["max_gap_s"], 86400)
        self.doc["requests"].pop()
        missing = self.run_doc(self.doc)
        self.assertEqual(missing["status"], "UNAVAILABLE")
        self.assertIn("absent", missing["delivery"]["error"])

    def test_repeatability_and_removed_publication(self):
        self.doc["requests"][1]["body"] = [self.record(1, 14), self.record(2, 22)]
        original = self.run_doc(self.doc)
        self.assertEqual(original, self.run_doc(copy.deepcopy(self.doc)))
        self.assertEqual(original["delivery"]["max_gap_s"], 8 * 3600)
        self.doc["requests"][1]["body"].pop()
        changed = self.run_doc(self.doc)
        self.assertEqual(changed["delivery"]["max_gap_s"], 16 * 3600)
        self.assertNotEqual(original["result_sha256"], changed["result_sha256"])

    def test_page_two_omission_is_unavailable(self):
        self.doc["requests"][1]["body"] = [self.record(i, 14) for i in range(100)]
        self.assertEqual(self.run_doc(self.doc)["status"], "UNAVAILABLE")
        self.query["page"] = 2
        self.doc["requests"].append({"path": self.base + "?" + urlencode(self.query),
                                     "status": 200, "body": []})
        result = self.run_doc(self.doc)
        self.assertEqual(result["delivery"]["publications"], 100)

    def test_http_and_binding(self):
        self.doc["requests"][1]["status"] = 503
        self.assertIn("503", self.run_doc(self.doc)["delivery"]["error"])
        self.doc["requests"][1]["path"] += "&other=1"
        with self.assertRaisesRegex(ValueError, "mismatching"):
            self.run_doc(self.doc)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            replay.replay(b"{}", "0" * 64)

    def test_invalid_observation_and_repository(self):
        for key, value in (("repository", "another/repo"), ("observed_at", "2026-12-08T06:00:00"),
                           ("schema", "other")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_doc({**self.doc, key: value})

    def test_module_cli_emits_unavailable_with_nonzero_status(self):
        self.doc["requests"].pop()
        raw = json.dumps(self.doc).encode()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.json"
            path.write_bytes(raw)
            result = subprocess.run([sys.executable, "-m", "tools.replay_heartbeat_delivery",
                                     str(path), "--sha256", hashlib.sha256(raw).hexdigest()],
                                    cwd=Path(__file__).resolve().parents[1], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)["status"], "UNAVAILABLE")
