"""Offline tests for the 101,746-record UI CKKS CLI bridge.

Does not invoke Go or contact a server. Run with
  .venv/bin/python -m unittest discover -s webui/tests -p 'test_diabetes_full_ckks_bridge.py' -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import ckks_bridge, heart_query  # noqa: E402


class FullDiabetesBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.core, self.pipeline = root / "core", root / "diabetes"
        self.core.mkdir()
        self.pipeline.mkdir()
        self.binary = self.core / ("diabetes-network.exe" if os.name == "nt" else "diabetes-network")
        self.binary.write_bytes(b"fake binary")
        (self.pipeline / "preprocessor.joblib").write_bytes(b"trusted fixture")
        (self.pipeline / "database_vectors.csv").write_bytes(b"synthetic fixture")
        (self.pipeline / "database_ids.csv").write_bytes(b"record_id\n")
        (self.pipeline / "metadata.json").write_text(json.dumps({
            "dataset": "diabetes", "padded_dimension": 64, "registered_records": 101746,
        }), encoding="utf-8")
        self.addCleanup(patch.stopall)
        patch.object(ckks_bridge, "core_dir", return_value=self.core).start()
        patch.object(heart_query, "pipeline_dir", return_value=self.pipeline).start()
        patch.dict(os.environ, {"VEIL_CKKS_DIABETES_MODE": "full"}).start()
        self.query = [1.0] + [0.0] * 63

    def test_ready_without_sample_state(self):
        ok, msg = ckks_bridge.readiness("diabetes")
        self.assertTrue(ok, msg)
        self.assertIn("101,746", msg)
        self.assertFalse((self.core / "data/client/diabetes-ui-sample64").exists())

    def test_missing_full_binary_fails_closed(self):
        self.binary.unlink()
        ok, msg = ckks_bridge.readiness("diabetes")
        self.assertFalse(ok)
        self.assertIn("diabetes-network", msg)

    def test_search_passes_custom_query_and_reads_full_topk(self):
        def fake_run(command, **kwargs):
            self.assertIn("-query-file", command)
            self.assertIn("-pipeline-dir", command)
            self.assertEqual(command[command.index("-max-records") + 1], "0")
            query_path = Path(command[command.index("-query-file") + 1])
            self.assertEqual(len(query_path.read_text().strip().split(",")), 64)
            report_file = Path(command[command.index("-output") + 1])
            report_file.write_text(json.dumps({
                "dataset": "diabetes", "dimension": 64, "records": 101746,
                "top_k": [{"rank": i, "record_id": f"D{i:05d}", "score": 1 - i / 100}
                          for i in range(1, 6)],
            }))
            return SimpleNamespace(returncode=0, stderr="")
        with patch.object(ckks_bridge.subprocess, "run", side_effect=fake_run) as mock_run:
            result = ckks_bridge.search(self.query, 5, dataset="diabetes")
        mock_run.assert_called_once()
        self.assertEqual(result["searched"], 101746)
        self.assertTrue(result["encrypted"])
        self.assertEqual(result["hits"][0]["record_id"], "D00001")
        self.assertFalse(any(self.core.rglob("secret.key")))

    def test_wrong_record_count_rejected(self):
        def fake_run(command, **kwargs):
            output = Path(command[command.index("-output") + 1])
            output.write_text(json.dumps({
                "dataset": "diabetes", "dimension": 64, "records": 8192,
                "top_k": [{"rank": i, "record_id": f"D{i:05d}", "score": 0.9}
                          for i in range(1, 6)],
            }))
            return SimpleNamespace(returncode=0, stderr="")
        with patch.object(ckks_bridge.subprocess, "run", side_effect=fake_run):
            with self.assertRaisesRegex(ckks_bridge.BridgeError, "DB 건수"):
                ckks_bridge.search(self.query, 5, dataset="diabetes")

    def test_client_failure_never_falls_back(self):
        with patch.object(ckks_bridge.subprocess, "run", return_value=SimpleNamespace(returncode=1, stderr="bad")):
            with self.assertRaisesRegex(ckks_bridge.BridgeError, "전체 CKKS 검색이 실패"):
                ckks_bridge.search(self.query, 5, dataset="diabetes")

    def test_invalid_vector_not_executed(self):
        with patch.object(ckks_bridge.subprocess, "run") as fake:
            with self.assertRaises(ckks_bridge.BridgeError):
                ckks_bridge.search([1.0] + [0.0] * 31, 5, dataset="diabetes")
            with self.assertRaises(ckks_bridge.BridgeError):
                ckks_bridge.search([0.0] * 64, 5, dataset="diabetes")
            fake.assert_not_called()


if __name__ == "__main__":
    unittest.main()
