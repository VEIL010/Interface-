"""Offline CKKS UI bridge tests. No Go executable, UCI download or HTTP server required."""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

WEBUI = Path(__file__).resolve().parents[1]
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(WEBUI))
sys.path.insert(0, str(ROOT / "tools"))

from app import ckks_bridge, heart_query  # noqa: E402
from prepare_diabetes_ckks_ui import export  # noqa: E402


class DiabetesCKKSBridgeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.pipeline, self.core = root / "pipeline", root / "core"
        self.pipeline.mkdir()
        (self.pipeline / "preprocessor.joblib").write_bytes(b"trusted local fixture")
        (self.pipeline / "metadata.json").write_text(json.dumps({
            "dataset": "diabetes", "padded_dimension": 64,
            "registered_records": 101746,
        }), encoding="utf-8")
        vector = [1.0] + [0.0] * 63
        with (self.pipeline / "database_vectors.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            for _ in range(1004):
                writer.writerow(vector)
        with (self.pipeline / "database_ids.csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["record_id"])
            for i in range(1, 1005):
                writer.writerow([f"D{i:05d}"])
        with (self.pipeline / "query_vectors.csv").open("w", newline="", encoding="utf-8") as stream:
            csv.writer(stream).writerow(vector)
        self.sample = export(self.pipeline, self.core / "data/diabetes/ui-sample-64")
        state = self.core / "data/client/diabetes-ui-sample64"
        state.mkdir(parents=True)
        (state / "secret.key").write_bytes(b"test-only")
        (state / "session.json").write_text(json.dumps({
            "dimension": 64, "record_ids": [f"D{i:05d}" for i in range(1, 1005)],
            "session_id": "a" * 40,
        }), encoding="utf-8")
        (self.core / ("ckks-client.exe" if os.name == "nt" else "ckks-client")).touch()
        self.p1 = patch.object(ckks_bridge, "core_dir", return_value=self.core)
        self.p2 = patch.object(heart_query, "pipeline_dir", return_value=self.pipeline)
        self.p1.start(); self.p2.start()
        self.addCleanup(self.p1.stop); self.addCleanup(self.p2.stop)

    def test_readiness_and_sample_count(self):
        ok, reason = ckks_bridge.readiness("diabetes")
        self.assertTrue(ok, reason)
        self.assertIn("1,004", reason)

    def test_different_preprocessor_fails_closed(self):
        (self.pipeline / "preprocessor.joblib").write_bytes(b"different fit")
        ok, reason = ckks_bridge.readiness("diabetes")
        self.assertFalse(ok)
        self.assertIn("전처리기", reason)

    def test_changed_database_fails_closed(self):
        with (self.pipeline / "database_vectors.csv").open("a", encoding="utf-8") as f:
            f.write("\n")
        ok, reason = ckks_bridge.readiness("diabetes")
        self.assertFalse(ok)
        self.assertIn("전체 DB", reason)

    def test_search_uses_diabetes_state_without_plaintext_fallback(self):
        def fake_run(command, **_kwargs):
            self.assertIn(str(Path("data/client/diabetes-ui-sample64")), command[3])
            target = Path(command[command.index("-output") + 1])
            target.write_text(json.dumps({
                "dimension": 64, "records": 1004,
                "top_k": [{"rank": i, "record_id": f"D{i:05d}", "ckks_score": 0.95 - i / 100}
                          for i in range(1, 6)],
            }), encoding="utf-8")
            return SimpleNamespace(returncode=0, stderr="")
        with patch.object(ckks_bridge.subprocess, "run", side_effect=fake_run) as runner:
            result = ckks_bridge.search([1.0] + [0.0] * 63, 5, dataset="diabetes")
        self.assertEqual(result["searched"], 1004)
        self.assertEqual(len(result["hits"]), 5)
        self.assertTrue(result["encrypted"])
        runner.assert_called_once()

    def test_wrong_dimension_does_not_invoke_client(self):
        with patch.object(ckks_bridge.subprocess, "run") as runner:
            with self.assertRaises(ckks_bridge.BridgeError):
                ckks_bridge.search([1.0] + [0.0] * 31, 5, dataset="diabetes")
        runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
