"""Local-only bridge: trusted Interface backend invokes the CKKS client CLI.

The browser never receives the secret key. The evaluation server receives only
ciphertexts. Plaintext clinical inputs are transformed on the trusted Interface
backend, not on the evaluation server. Research demo only; no remote hosting.
"""
from __future__ import annotations

import csv
import json
import math
import os
import subprocess
import tempfile
import time
from pathlib import Path

from . import heart_query

# Repositories are expected to be siblings: ~/CyperCare/Interface- and BlindMatchCore.
DEFAULT_CORE = Path(__file__).resolve().parents[2].parent / "BlindMatchCore"
MAX_RESULTS = 10


class BridgeError(RuntimeError):
    """A local CKKS execution prerequisite or request failed."""


def core_dir() -> Path:
    return Path(os.environ.get("VEIL_CKKS_CORE_DIR") or DEFAULT_CORE).expanduser().resolve()


def client_path() -> Path:
    # No user-controlled path: environment configured by local operator only.
    # Windows 에서 go build 는 ckks-client.exe 를 만든다.
    name = "ckks-client.exe" if os.name == "nt" else "ckks-client"
    return core_dir() / name


def state_dir() -> Path:
    override = os.environ.get("VEIL_CKKS_HEART_STATE_DIR")
    return Path(override).expanduser().resolve() if override else core_dir() / "data/client/heart"


def readiness() -> tuple[bool, str]:
    if not (heart_query.pipeline_dir("heart") / "preprocessor.joblib").is_file():
        return False, "Heart 32D 전처리기가 없습니다. VEIL_PIPELINE_DIR을 확인하세요."
    if not (heart_query.pipeline_dir("heart") / "metadata.json").is_file():
        return False, "Heart 전처리 metadata.json이 없습니다."
    if not client_path().is_file():
        return False, "BlindMatchCore/ckks-client가 없습니다. 먼저 go build를 실행하세요."
    if not (state_dir() / "session.json").is_file() or not (state_dir() / "secret.key").is_file():
        return False, "Heart Client 세션이 없습니다. ckks-client setup을 먼저 실행하세요."
    try:
        meta = json.loads((state_dir() / "session.json").read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return False, "Heart Client의 session.json을 읽을 수 없습니다."
    if meta.get("dimension") != 32 or not isinstance(meta.get("record_ids"), list) or not meta["record_ids"]:
        return False, "Client 세션이 Heart 32D 데이터셋과 맞지 않습니다."
    return True, "CKKS Client 준비 완료 (로컬 서버 8300 연결은 검색 시 확인)"


def search(vector: list[float], top_k: int) -> dict:
    """Run the existing, audited Go CLI with one normalized Heart 32D query.

    Does NOT switch to plaintext on failure. Uses a private temporary directory
    for the query CSV and JSON report, never a shared/global query.csv file.
    """
    ready, reason = readiness()
    if not ready:
        raise BridgeError(reason)
    if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= MAX_RESULTS:
        raise BridgeError("Top-K 값이 지원 범위를 벗어났습니다.")
    if len(vector) != 32 or not all(math.isfinite(float(x)) for x in vector):
        raise BridgeError("질의 벡터는 유한한 값의 32차원이어야 합니다.")
    norm = math.sqrt(sum(float(x) ** 2 for x in vector))
    if abs(norm - 1.0) > 1e-4:
        raise BridgeError("질의 벡터가 L2 정규화되어 있지 않습니다.")

    with tempfile.TemporaryDirectory(prefix="cypercare-ckks-") as directory:
        path = Path(directory)
        query_csv = path / "query.csv"
        result_json = path / "result.json"
        with query_csv.open("w", encoding="utf-8", newline="") as handle:
            csv.writer(handle).writerow([format(float(x), ".17g") for x in vector])
        command = [
            str(client_path()), "search", "-state-dir", str(state_dir()),
            "-query-file", str(query_csv), "-topk", str(top_k),
            "-output", str(result_json),
        ]
        start = time.perf_counter()
        try:
            completed = subprocess.run(
                command, cwd=str(core_dir()), capture_output=True,
                text=True, timeout=120, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise BridgeError("암호화 검색 요청 시간이 초과되었습니다. CKKS 서버를 확인하세요.") from exc
        except OSError as exc:
            raise BridgeError("CKKS Client 실행에 실패했습니다. 실행 권한과 경로를 확인하세요.") from exc
        elapsed_ms = (time.perf_counter() - start) * 1000
        if completed.returncode != 0:
            # Do not return raw process logs or paths to a browser.
            if "unknown session" in completed.stderr.lower():
                raise BridgeError("CKKS 서버 세션이 만료되었습니다. ckks-client setup을 다시 실행하세요.")
            raise BridgeError("암호화 검색에 실패했습니다. 8300 서버 상태와 Client 세션을 확인하세요.")
        try:
            data = json.loads(result_json.read_text(encoding="utf-8"))
            raw_hits = data["top_k"]
            records = int(data["records"])
            dimension = int(data["dimension"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise BridgeError("CKKS Client 결과 JSON을 읽을 수 없습니다.") from exc
        if dimension != 32 or not isinstance(raw_hits, list) or len(raw_hits) != top_k or records < top_k:
            raise BridgeError("CKKS Client가 예상하지 못한 형식의 검색 결과를 반환했습니다.")
        hits = []
        for i, hit in enumerate(raw_hits, 1):
            try:
                rank = int(hit["rank"])
                record_id = str(hit["record_id"])
                score = float(hit["ckks_score"])
            except (TypeError, KeyError, ValueError) as exc:
                raise BridgeError("암호화 검색 결과의 순위·점수를 해석하지 못했습니다.") from exc
            if rank != i or not record_id or not math.isfinite(score):
                raise BridgeError("암호화 검색 결과에 잘못된 값이 있습니다.")
            hits.append({"rank": rank, "record_id": record_id, "score": score})
        return {"hits": hits, "searched": records, "encrypted": True, "elapsed_ms": round(elapsed_ms, 2)}
