"""데이터셋 모드별 DB 등록: heart 13개 · diabetes 15개, 모드마다 활성 등록본이 따로다."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import httpx
import numpy as np
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import enrollment as institution  # noqa: E402


class ModeSearchAPI:
    """Medical-Search-API 의 모드별 활성 등록본 계약 (active_by_mode, 등록본 ID 로 검색)."""
    def __init__(self):
        self.actives, self.data = {}, {}

    def request(self, method, path, content=b""):
        if method == "GET" and path == "/v1/meta":
            return httpx.Response(200, json={"active": self.actives.get("heart"), "active_by_mode": self.actives})
        body = json.loads(content)
        if path == "/v1/datasets":
            mode = body.get("mode", "heart")
            self.data[body["dataset_id"]] = body
            self.actives[mode] = {key: body[key] for key in ("dataset_id", "transformer_hash", "name", "scheme", "records", "dimension")} | {"mode": mode}
            return httpx.Response(201, json={"active": self.actives[mode]})
        if path == "/v1/search":
            active = next((a for a in self.actives.values() if a["dataset_id"] == body["dataset_id"]), None)
            if not active or active["transformer_hash"] != body["transformer_hash"]:
                return httpx.Response(409, json={"error": {"code": "dataset_changed", "message": "changed"}})
            data = self.data[body["dataset_id"]]
            scores = np.asarray(data["vectors"]) @ np.asarray(body["vector"])
            order = np.argsort(-scores, kind="stable")[:body["top_k"]]
            return httpx.Response(200, json={"dataset_id": body["dataset_id"], "encrypted": False, "searched": len(scores),
                                             "results": [{"rank": i + 1, "record_id": data["ids"][j], "score": float(scores[j])}
                                                         for i, j in enumerate(order)]})
        return httpx.Response(404)


class EnrollmentModeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = ModeSearchAPI()
        transport = httpx.MockTransport(lambda request: self.server.request(
            request.method, request.url.raw_path.decode(), request.content))
        self.client = TestClient(institution.create_app(Path(self.temp.name), "http://testserver", "key", transport))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def enroll(self, dataset, name):
        csv_text = self.client.get(f"/api/sample?dataset={dataset}").text
        mapping = self.client.post("/api/inspect", json={"csv_text": csv_text, "dataset": dataset}).json()["mapping"]
        preview = self.client.post("/api/preview", json={"csv_text": csv_text, "mapping": mapping, "name": name, "dataset": dataset})
        self.assertEqual(preview.status_code, 200, preview.text)
        res = self.client.post("/api/register", json={"preview_id": preview.json()["preview_id"], "scheme": "plaintext", "dataset": dataset})
        self.assertEqual(res.status_code, 200, res.text)
        return preview.json(), res.json()["active"]

    def test_schema_per_mode(self):
        heart = self.client.get("/api/schema").json()
        diabetes = self.client.get("/api/schema?dataset=diabetes").json()
        self.assertEqual((len(heart["fields"]), heart["dataset"]["key"]), (13, "heart"))
        self.assertEqual((len(diabetes["fields"]), diabetes["dataset"]["key"]), (15, "diabetes"))
        self.assertEqual([d["key"] for d in diabetes["datasets"]], ["heart", "diabetes"])
        self.assertEqual(self.client.get("/api/schema?dataset=nope").status_code, 422)

    def test_diabetes_csv_enrolls_with_text_categories_and_age_bands(self):
        preview, active = self.enroll("diabetes", "당뇨 테스트")
        self.assertEqual(preview["records"], 40)
        first = preview["sample"][0]
        self.assertEqual(first["age"], 35.0)                     # [30-40) → 35
        self.assertEqual(first["max_glu_serum"], ">300")
        self.assertIn("encounter_id", preview["ignored_columns"])
        self.assertEqual(active["mode"], "diabetes")
        manifest = json.loads((Path(self.temp.name) / active["dataset_id"] / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["mode"], len(manifest["numeric_columns"]), len(manifest["categorical_columns"])), ("diabetes", 9, 6))
        status = self.client.get("/api/status?dataset=diabetes").json()
        self.assertTrue(status["query_ready"])
        self.assertIn("Steady", status["categories"]["insulin"])
        values = {key: "" if value is None else str(value) for key, value in first.items()}
        res = self.client.post("/api/search", json={"dataset": "diabetes", "dataset_id": active["dataset_id"], "values": values, "top_k": 3})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["results"][0]["record_id"], "R000001")
        self.assertGreater(res.json()["results"][0]["score"], 0.999)

    def test_modes_do_not_replace_each_other(self):
        _, heart = self.enroll("heart", "심장 테스트")
        _, diabetes = self.enroll("diabetes", "당뇨 테스트")
        self.assertEqual(self.client.get("/api/status").json()["active"]["dataset_id"], heart["dataset_id"])
        self.assertEqual(self.client.get("/api/status?dataset=diabetes").json()["active"]["dataset_id"], diabetes["dataset_id"])
        self.assertTrue(self.client.get("/api/status").json()["query_ready"])
        self.assertTrue(self.client.get("/api/status?dataset=diabetes").json()["query_ready"])
        # 다른 모드의 등록본 ID 로 검색하면 거절
        heart_values = {f["key"]: f["example"] for f in institution.SCHEMAS["heart"].fields}
        wrong = self.client.post("/api/search", json={"dataset": "heart", "dataset_id": diabetes["dataset_id"], "values": heart_values, "top_k": 3})
        self.assertEqual((wrong.status_code, wrong.json()["error"].get("code")), (409, "dataset_changed"))
        right = self.client.post("/api/search", json={"dataset": "heart", "dataset_id": heart["dataset_id"], "values": heart_values, "top_k": 3})
        self.assertEqual(right.status_code, 200, right.text)

    def test_invalid_diabetes_values_point_to_fields(self):
        text = "age,time_in_hospital,num_lab_procedures,num_procedures,num_medications,number_outpatient,number_emergency," \
               "number_inpatient,number_diagnoses,admission_type_id,max_glu_serum,A1Cresult,insulin,change,diabetesMed\n" \
               "[70-60),4,44,1,16,0,0,0,9,1,None,>8,Maybe,Ch,Yes\n"
        mapping = self.client.post("/api/inspect", json={"csv_text": text, "dataset": "diabetes"}).json()["mapping"]
        self.assertEqual(mapping["A1Cresult"], "A1Cresult")
        res = self.client.post("/api/preview", json={"csv_text": text, "mapping": mapping, "name": "bad", "dataset": "diabetes"})
        self.assertEqual(res.status_code, 422)
        self.assertEqual({issue["field"] for issue in res.json()["error"]["issues"]}, {"age", "insulin"})

    def test_preview_mode_must_match_register_mode(self):
        csv_text = self.client.get("/api/sample?dataset=diabetes").text
        mapping = self.client.post("/api/inspect", json={"csv_text": csv_text, "dataset": "diabetes"}).json()["mapping"]
        preview = self.client.post("/api/preview", json={"csv_text": csv_text, "mapping": mapping, "name": "x", "dataset": "diabetes"}).json()
        res = self.client.post("/api/register", json={"preview_id": preview["preview_id"], "scheme": "plaintext", "dataset": "heart"})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.server.actives, {})


if __name__ == "__main__":
    unittest.main()
