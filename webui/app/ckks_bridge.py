"""Local, trusted UI backend -> CKKS Go client -> localhost evaluation server.

Only the Go client has the secret key. Neither the browser nor the evaluation
server sees it. CKKS errors never fall back to a plaintext search.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import heart_query

DEFAULT_CORE = Path(__file__).resolve().parents[2].parent / "BlindMatchCore"
MAX_RESULTS = 10
DIMENSIONS = {"heart": 32, "diabetes": 64}
FULL_DIABETES_MODE = "full"  # Explicit operator opt-in; sample remains default.
FULL_TIMEOUT_SECONDS = 300


class BridgeError(RuntimeError):
    """A CKKS prerequisite or encrypted-search operation failed."""


def core_dir() -> Path:
    return Path(os.environ.get("VEIL_CKKS_CORE_DIR") or DEFAULT_CORE).expanduser().resolve()


def client_path() -> Path:
    return core_dir() / ("ckks-client.exe" if os.name == "nt" else "ckks-client")


def state_dir(dataset: str = "heart") -> Path:
    if dataset not in DIMENSIONS:
        raise BridgeError("지원하지 않는 CKKS 데이터셋입니다.")
    if dataset == "heart":
        env, suffix = "VEIL_CKKS_HEART_STATE_DIR", "data/client/heart"
    else:
        env, suffix = "VEIL_CKKS_DIABETES_STATE_DIR", "data/client/diabetes-ui-sample64"
    override = os.environ.get(env)
    return Path(override).expanduser().resolve() if override else core_dir() / suffix


def diabetes_mode() -> str:
    """Local operator switch; never controlled by a browser request."""
    return os.environ.get("VEIL_CKKS_DIABETES_MODE", "sample").strip().lower()


def full_client_path() -> Path:
    name = "diabetes-network.exe" if os.name == "nt" else "diabetes-network"
    return core_dir() / name


def _full_diabetes_ready(pipeline: Path) -> tuple[bool, str]:
    if not full_client_path().is_file():
        return False, "BlindMatchCore/diabetes-network가 없습니다. Go 전체 검색 CLI를 빌드하세요."
    try:
        meta = json.loads((pipeline / "metadata.json").read_text(encoding="utf-8"))
        records = meta.get("registered_records")
        if meta.get("dataset") != "diabetes" or meta.get("padded_dimension") != 64:
            return False, "Diabetes 전체 CKKS에는 64D 전처리 데이터가 필요합니다."
        if type(records) is not int or records < 1:
            return False, "전체 DB 등록 건수 메타데이터가 올바르지 않습니다."
        for name in ("database_vectors.csv", "database_ids.csv"):
            if not (pipeline / name).is_file() or (pipeline / name).stat().st_size == 0:
                return False, f"전체 DB의 {name} 파일을 찾을 수 없습니다."
    except (OSError, ValueError, TypeError):
        return False, "Diabetes 전체 DB 메타데이터를 읽지 못했습니다."
    return True, f"Diabetes 전체 CKKS {records:,}건 준비 완료 (8300 서버는 검색 시 확인)"


def _search_full_diabetes(vector: list[float], top_k: int) -> dict:
    pipeline = heart_query.pipeline_dir("diabetes").expanduser().resolve()
    records_expected = json.loads((pipeline / "metadata.json").read_text(encoding="utf-8"))["registered_records"]
    with tempfile.TemporaryDirectory(prefix="veil-full-ckks-") as tmp:
        path = Path(tmp)
        query_file, report_file = path / "query.csv", path / "report.json"
        with query_file.open("w", encoding="utf-8", newline="") as handle:
            csv.writer(handle).writerow([format(float(x), ".17g") for x in vector])
        command = [
            str(full_client_path()), "-pipeline-dir", str(pipeline),
            "-query-file", str(query_file), "-max-records", "0",
            "-topk", str(top_k), "-output", str(report_file),
        ]
        start = time.perf_counter()
        try:
            completed = subprocess.run(command, cwd=str(core_dir()), capture_output=True,
                                       text=True, timeout=FULL_TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired as exc:
            raise BridgeError("전체 CKKS 검색 시간이 초과되었습니다. 서버(8300)와 리소스를 확인하세요.") from exc
        except OSError as exc:
            raise BridgeError("Diabetes 전체 CKKS 클라이언트를 실행하지 못했습니다.") from exc
        elapsed_ms = (time.perf_counter() - start) * 1000
        if completed.returncode != 0:
            # Subprocess logs can expose paths and test data; do not send to browser.
            raise BridgeError("전체 CKKS 검색이 실패했습니다. 8300 서버 로그와 diabetes-network 출력을 확인하세요.")
        try:
            report = json.loads(report_file.read_text(encoding="utf-8"))
            records, dim = report["records"], report["dimension"]
            raw_hits = report["top_k"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BridgeError("Diabetes 전체 CKKS 결과를 읽을 수 없습니다.") from exc
        if (type(records) is not int or records != records_expected or dim != 64
                or report.get("dataset") != "diabetes"
                or type(raw_hits) is not list or len(raw_hits) != top_k):
            raise BridgeError("전체 CKKS 결과가 DB 건수·차원·Top-K와 일치하지 않습니다.")
        items = []
        seen = set()
        for rank, hit in enumerate(raw_hits, 1):
            try:
                item_rank, record_id, score = hit["rank"], hit["record_id"], hit["score"]
                if (type(item_rank) is not int or item_rank != rank or
                        not isinstance(record_id, str) or not record_id or
                        type(score) not in (float, int) or not math.isfinite(score) or
                        record_id in seen):
                    raise ValueError("invalid CKKS hit")
            except (TypeError, KeyError, ValueError) as exc:
                raise BridgeError("전체 CKKS Top-K 데이터가 잘못되었습니다.") from exc
            seen.add(record_id)
            items.append({"rank": rank, "record_id": record_id, "score": float(score)})
        return {"hits": items, "searched": records, "encrypted": True,
                "elapsed_ms": round(elapsed_ms, 2),
                "dataset": f"Diabetes full CKKS ({records:,} records)"}


def diabetes_data_dir() -> Path:
    override = os.environ.get("VEIL_CKKS_DIABETES_DATA_DIR")
    return Path(override).expanduser().resolve() if override else core_dir() / "data/diabetes/ui-sample-64"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _diabetes_sample_check(ids: list[str], state_file: Path) -> tuple[bool, str]:
    """Prevent mixing the 101,746-record UI preprocessor with a separately fit sample.

    A sample is exported FROM the full, fitted pipeline, not re-fit on 1,024 rows.
    The encrypted client session must be created after that exact export.
    """
    path = diabetes_data_dir()
    manifest_file = path / "ui_manifest.json"
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        source = heart_query.pipeline_dir("diabetes")
        metadata = json.loads((source / "metadata.json").read_text(encoding="utf-8"))
        if metadata.get("dataset") != "diabetes" or metadata.get("padded_dimension") != 64:
            return False, "Diabetes 전체 전처리기는 64D여야 합니다."
        if manifest.get("dataset") != "diabetes" or manifest.get("dimension") != 64:
            return False, "Diabetes 샘플 정보가 올바르지 않습니다."
        if manifest.get("sample_records") != len(ids) or not 1 <= len(ids) <= 8192:
            return False, "Diabetes CKKS 세션과 샘플 건수가 다릅니다."
        if manifest.get("source_preprocessor_sha256") != _sha256(source / "preprocessor.joblib"):
            return False, "Diabetes 전처리기가 변경되었습니다. 샘플 추출 및 CKKS setup을 다시 하세요."
        if manifest.get("source_metadata_sha256") != _sha256(source / "metadata.json"):
            return False, "Diabetes metadata가 변경되었습니다. 샘플을 다시 만드세요."
        stat = (source / "database_vectors.csv").stat()
        if (manifest.get("source_database_size") != stat.st_size
                or manifest.get("source_database_mtime_ns") != stat.st_mtime_ns):
            return False, "Diabetes 전체 DB 파일이 변경되었습니다. 샘플 추출 및 CKKS setup을 다시 하세요."
        if manifest.get("sample_database_sha256") != _sha256(path / "database.csv"):
            return False, "Diabetes CKKS 샘플 DB가 변경되었습니다. 다시 setup하세요."
        if manifest.get("sample_ids_sha256") != _sha256(path / "ids.txt"):
            return False, "Diabetes CKKS 샘플 ID 파일이 변경되었습니다."
        if (path / "ids.txt").read_text(encoding="utf-8").split() != ids:
            return False, "Diabetes CKKS Client 세션의 기록 ID가 샘플과 다릅니다."
        if state_file.stat().st_mtime_ns < manifest_file.stat().st_mtime_ns:
            return False, "샘플 추출 후 CKKS setup을 다시 실행해 주세요."
    except (OSError, ValueError, TypeError, KeyError):
        return False, "Diabetes CKKS 샘플이 준비되지 않았습니다. 추출 스크립트를 먼저 실행하세요."
    return True, ""


def readiness(dataset: str = "heart") -> tuple[bool, str]:
    if dataset not in DIMENSIONS:
        return False, "지원하지 않는 CKKS 데이터셋입니다."
    dimension = DIMENSIONS[dataset]
    pipeline = heart_query.pipeline_dir(dataset)
    if not (pipeline / "preprocessor.joblib").is_file() or not (pipeline / "metadata.json").is_file():
        return False, f"{dataset} 전처리 산출물이 없습니다. 파이프라인 경로를 확인하세요."
    if dataset == "diabetes" and diabetes_mode() == FULL_DIABETES_MODE:
        return _full_diabetes_ready(pipeline)
    if dataset == "diabetes" and diabetes_mode() != "sample":
        return False, "VEIL_CKKS_DIABETES_MODE는 sample 또는 full이어야 합니다."
    if not client_path().is_file():
        return False, "BlindMatchCore/ckks-client가 없습니다. 먼저 go build를 실행하세요."
    session = state_dir(dataset) / "session.json"
    if not session.is_file() or not (state_dir(dataset) / "secret.key").is_file():
        return False, f"{dataset} CKKS Client 세션이 없습니다. ckks-client setup을 먼저 실행하세요."
    try:
        data = json.loads(session.read_text(encoding="utf-8"))
        ids = data.get("record_ids")
        if data.get("dimension") != dimension or not isinstance(ids, list) or not ids:
            return False, f"CKKS Client 세션의 데이터 차원이 {dimension}D와 맞지 않습니다."
        if len(ids) > 8192 or len(set(ids)) != len(ids) or not all(isinstance(i, str) and i for i in ids):
            return False, "CKKS Client 세션의 기록 ID 목록이 올바르지 않습니다."
        if dataset == "diabetes":
            valid, reason = _diabetes_sample_check(ids, session)
            if not valid:
                return False, reason
    except (OSError, ValueError, TypeError):
        return False, "CKKS Client session.json을 확인할 수 없습니다."
    return True, f"{dataset} CKKS {len(ids):,}건 세션 준비 완료 (서버 연결은 검색 시 확인)"


def search(vector: list[float], top_k: int, dataset: str = "heart") -> dict:
    """Send one L2-normalized vector to a trusted Go CKKS client via a temp CSV."""
    ready, reason = readiness(dataset)
    if not ready:
        raise BridgeError(reason)
    if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= MAX_RESULTS:
        raise BridgeError("Top-K 값이 지원 범위를 벗어났습니다.")
    dimension = DIMENSIONS[dataset]
    if len(vector) != dimension or not all(math.isfinite(float(x)) for x in vector):
        raise BridgeError(f"CKKS Query는 유한한 {dimension}차원 벡터여야 합니다.")
    if abs(math.sqrt(sum(float(x) ** 2 for x in vector)) - 1) > 1e-4:
        raise BridgeError("CKKS Query가 L2 정규화되지 않았습니다.")
    if dataset == "diabetes" and diabetes_mode() == FULL_DIABETES_MODE:
        return _search_full_diabetes(vector, top_k)
    with tempfile.TemporaryDirectory(prefix="cypercare-ckks-") as tmp:
        query_csv, result_json = Path(tmp) / "query.csv", Path(tmp) / "result.json"
        with query_csv.open("w", encoding="utf-8", newline="") as handle:
            csv.writer(handle).writerow([format(float(x), ".17g") for x in vector])
        command = [str(client_path()), "search", "-state-dir", str(state_dir(dataset)),
                   "-query-file", str(query_csv), "-topk", str(top_k), "-output", str(result_json)]
        start = time.perf_counter()
        try:
            completed = subprocess.run(command, cwd=str(core_dir()), capture_output=True,
                                       text=True, timeout=240, check=False)
        except subprocess.TimeoutExpired as exc:
            raise BridgeError("CKKS 검색 시간 초과. 8300 서버 상태를 확인하세요.") from exc
        except OSError as exc:
            raise BridgeError("CKKS Client 실행 실패. 빌드 및 실행 권한을 확인하세요.") from exc
        elapsed_ms = (time.perf_counter() - start) * 1000
        if completed.returncode != 0:
            if "unknown session" in completed.stderr.lower():
                raise BridgeError("CKKS 서버 세션이 사라졌습니다. ckks-client setup을 다시 실행하세요.")
            raise BridgeError("CKKS 암호화 검색 실패. 8300 서버 및 Client 세션을 확인하세요.")
        try:
            data = json.loads(result_json.read_text(encoding="utf-8"))
            hits = data["top_k"]
            records = int(data["records"])
            response_dim = int(data["dimension"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BridgeError("CKKS 결과 JSON을 읽지 못했습니다.") from exc
        if response_dim != dimension or not isinstance(hits, list) or len(hits) != top_k or records < top_k:
            raise BridgeError("CKKS 결과 차원·건수·순위가 올바르지 않습니다.")
        items = []
        for expected_rank, hit in enumerate(hits, 1):
            try:
                rank, record_id, score = int(hit["rank"]), str(hit["record_id"]), float(hit["ckks_score"])
            except (TypeError, ValueError, KeyError) as exc:
                raise BridgeError("CKKS 결과를 해석하지 못했습니다.") from exc
            if rank != expected_rank or not record_id or not math.isfinite(score):
                raise BridgeError("CKKS 결과에 올바르지 않은 값이 있습니다.")
            items.append({"rank": rank, "record_id": record_id, "score": score})
        return {"hits": items, "searched": records, "encrypted": True,
                "elapsed_ms": round(elapsed_ms, 2),
                "dataset": "Diabetes CKKS sample" if dataset == "diabetes" else "Heart CKKS session"}
