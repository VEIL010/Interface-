"""의료 속성 질의: 입력 검증 → 벡터화 → Medical-Search-API(또는 로컬 CKKS) 호출.

데이터셋 모드(modes.py)에 따라 입력란 · 전처리기 · 검색 DB 가 달라진다.
    heart     13개 속성 → 32D · 평문(검색 API dataset=heart) 또는 CKKS(로컬 Go Client)
    diabetes  15개 속성 → 64D · 평문 또는 로컬 CKKS 샘플


이 서버는 의료기관(클라이언트) 역할이다. 원본 속성은 여기서 벡터로 바꾸고,
검색 서버에는 벡터만 보낸다. 지금은 평문 기준 검색(scheme=plaintext)만 연결되어 있다.

환경 변수
    VEIL_SEARCH_API_URL   Medical-Search-API 주소 (예: http://127.0.0.1:8200). 없으면 검색을 켜지 않는다.
    VEIL_SEARCH_API_KEY   API 가 키를 요구할 때 X-API-Key 로 보낸다.
    VEIL_PIPELINE_DIR     heart 산출물 폴더. 기본값은 webui/.pipeline-data.
    VEIL_DIABETES_PIPELINE_DIR  diabetes 산출물 폴더. 기본값은 webui/.pipeline-data-diabetes.

preprocessor.joblib 은 pickle 이다. 팀이 직접 만든 파일만 둔다.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from functools import lru_cache
from pathlib import Path

import httpx

from . import modes
from .backend import ACTOR_LABEL, STAGES, STATUS_LABEL
from .heart_fields import FIELDS  # noqa: F401  (heart 입력란 · 기존 import 호환)

PLAINTEXT = "plaintext"
CKKS = "ckks-hec3"

DEFAULT_PIPELINE_DIR = Path(__file__).resolve().parents[1] / ".pipeline-data"
TOP_K_OPTIONS = (3, 5, 10)
DEFAULT_TOP_K = 5
TIMEOUT_SECONDS = 5.0
META_TIMEOUT_SECONDS = 1.5   # 화면을 그릴 때 등록 DB 정보를 묻는 요청. 길게 기다리지 않는다
MISSING = "__MISSING__"

# 테스트에서 가짜 검색 서버를 끼울 때 쓴다 (httpx.MockTransport)
transport: httpx.BaseTransport | None = None


class SearchUnavailable(RuntimeError):
    """검색 서버에 닿지 못했거나 서버가 요청을 처리하지 못했다."""


def api_url() -> str | None:
    url = os.environ.get("VEIL_SEARCH_API_URL", "").strip().rstrip("/")
    return url or None


def _mode(mode) -> modes.Mode:
    return mode if isinstance(mode, modes.Mode) else modes.get(mode)


def pipeline_dir(mode=None) -> Path:
    return _mode(mode).pipeline_dir()


def preprocessor_ready(mode=None) -> bool:
    folder = pipeline_dir(mode)
    return (folder / "preprocessor.joblib").is_file() and (folder / "metadata.json").is_file()


def ckks_ready(mode=None) -> bool:
    if not _mode(mode).ckks:
        return False
    from . import ckks_bridge
    return ckks_bridge.readiness(_mode(mode).key)[0]


def plaintext_ready(mode=None) -> bool:
    return bool(api_url()) and preprocessor_ready(mode)


def enabled(mode=None) -> bool:
    """이 모드로 실제 검색을 할 수 있는지: 평문(검색 API + 전처리기) 또는 CKKS(heart 로컬 세션)."""
    return plaintext_ready(mode) or ckks_ready(mode)


def default_scheme(mode=None) -> str:
    """평문 검색 API 가 있으면 평문이 기본. 없고 CKKS 세션만 있으면 CKKS."""
    return PLAINTEXT if plaintext_ready(mode) or not ckks_ready(mode) else CKKS


# ───────────────────────── 입력 검증 ─────────────────────────


def parse(data: dict, mode=None) -> tuple[dict[str, str], dict, int, dict[str, str]]:
    """(화면에 되돌려 줄 값, 검증된 값, top_k, 필드별 오류)를 돌려준다.

    검증된 값에서 수치형은 float, 범주형은 선택한 옵션 값(str)이고, 비워 둔 선택 입력은 None 이다.
    """
    form: dict[str, str] = {}
    values: dict = {}
    errors: dict[str, str] = {}

    mode = _mode(mode)
    for field in mode.fields:
        key = field["key"]
        raw = data.get(key)
        text = "" if raw is None else str(raw).strip()  # 숫자 0 도 값이다
        form[key] = text
        if not text:
            if field["required"]:
                errors[key] = "선택하세요." if field["options"] else "값을 입력하세요."
            values[key] = None
            continue
        if field["options"]:
            if text not in {value for value, _ in field["options"]}:
                errors[key] = "목록에 있는 값을 선택하세요."
            values[key] = text
            continue
        try:
            number = float(text)
        except ValueError:
            number = math.nan
        if not math.isfinite(number):
            errors[key] = "숫자를 입력하세요."
        elif field["min"] is not None and number < field["min"]:
            errors[key] = f"{field['min']} 이상이어야 합니다."
        elif field["max"] is not None and number > field["max"]:
            errors[key] = f"{field['max']} 이하여야 합니다."
        elif field["step"] == "1" and not number.is_integer():
            errors[key] = "정수를 입력하세요."
        values[key] = number

    try:
        top_k = int(data.get("top_k", DEFAULT_TOP_K))
    except (TypeError, ValueError):
        top_k = 0
    if top_k not in TOP_K_OPTIONS:
        errors["top_k"] = "결과 개수를 선택하세요."
        top_k = DEFAULT_TOP_K
    scheme = str(data.get("scheme") or default_scheme(mode)).strip()
    if scheme not in (PLAINTEXT, CKKS):
        errors["scheme"] = "검색 방식을 선택하세요."
    elif scheme == CKKS and not mode.ckks:
        errors["scheme"] = f"{mode.name} 모드는 아직 CKKS 암호화 검색을 지원하지 않습니다."
    form["scheme"] = scheme
    form["dataset"] = mode.key
    return form, values, top_k, errors


# ───────────────────────── 벡터화 ─────────────────────────


def _fingerprint(folder: Path) -> tuple:
    """전처리 산출물이 다시 만들어지면 캐시를 새로 읽도록 파일 상태를 캐시 키에 넣는다."""
    stamp = []
    for name in ("preprocessor.joblib", "metadata.json"):
        try:
            stat = (folder / name).stat()
            stamp.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            stamp.append(None)
    return tuple(stamp)


@lru_cache(maxsize=4)
def _preprocessor(folder: str, keys: tuple[str, ...] = tuple(f["key"] for f in FIELDS), fingerprint: tuple = ()):
    import joblib  # 검색을 켠 경우에만 필요하다

    path = Path(folder)
    metadata = json.loads((path / "metadata.json").read_text(encoding="utf-8"))
    transformer = joblib.load(path / "preprocessor.joblib")
    numeric = list(metadata["numeric_columns"])
    categorical = list(metadata["categorical_columns"])
    if sorted(numeric + categorical) != sorted(keys):
        raise RuntimeError("전처리기의 입력 열과 화면의 입력란이 다릅니다.")
    encoder = transformer.named_transformers_["categorical"].named_steps["encode"]
    categories = {column: list(cats) for column, cats in zip(categorical, encoder.categories_)}
    # 첫 변환에만 드는 준비 비용(라이브러리 내부 초기화)을 여기서 한 번 치른다.
    # B·D 가 보여 주는 질의 한 건의 전처리 시간에 이 비용이 섞이지 않게 하려는 예열이라, 실패해도 무시한다.
    try:
        import pandas as pd

        dummy = {column: math.nan for column in numeric}
        dummy.update({column: categories[column][0] for column in categorical if categories[column]})
        transformer.transform(pd.DataFrame([dummy], columns=numeric + categorical))
    except Exception:  # noqa: BLE001
        pass
    return transformer, numeric, categorical, categories, int(metadata["padded_dimension"])


def _load(mode):
    mode = _mode(mode)
    folder = pipeline_dir(mode)
    return _preprocessor(str(folder), tuple(f["key"] for f in mode.fields), _fingerprint(folder))


def warm_up(mode=None) -> None:
    """전처리기 적재 · 라이브러리 import · 첫 변환 준비를 미리 끝낸다 (처음 한 번만 오래 걸린다).

    B·D 화면은 질의 한 건의 전처리 시간을 보여 주므로, 이 한 번뿐인 비용은 측정에서 뺀다.
    전처리기를 읽지 못하면 vectorize() 와 같은 RuntimeError 를 낸다.
    """
    import numpy  # noqa: F401  vectorize() 가 쓰는 라이브러리
    import pandas  # noqa: F401

    _load(mode)


def dimension(mode=None) -> int | None:
    """등록 벡터 차원 (metadata.json 의 padded_dimension). 읽지 못하면 None."""
    try:
        metadata = json.loads((pipeline_dir(mode) / "metadata.json").read_text(encoding="utf-8"))
        return int(metadata["padded_dimension"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _category(column: str, value: str | None, known: list[str]) -> str:
    """화면의 옵션 값을 전처리기가 학습한 범주 표기로 바꾼다.

    파이프라인은 범주형 열을 문자열로 바꿔 학습하므로, 원본이 실수였던 열(thal)은 범주가
    "3.0" 처럼 저장되어 있다. "3" 을 그대로 넘기면 모르는 범주로 취급되어 조용히 0 으로 인코딩된다.
    """
    if value is None:
        return MISSING
    if value in known:
        return value
    if value == "None" and MISSING in known:
        # diabetes 의 '검사 안 함(None)' 은 pandas 가 결측으로 읽어 __MISSING__ 범주로 학습된다
        return MISSING
    for candidate in known:
        try:
            if float(candidate) == float(value):
                return candidate
        except ValueError:
            continue
    raise RuntimeError(f"전처리기가 모르는 범주입니다: {column}")


def vectorize(values: dict, mode=None) -> list[float]:
    """파이프라인과 같은 순서로 변환한다: 결측 대체·스케일·원-핫 → 0 채움 → L2 정규화."""
    import numpy as np
    import pandas as pd

    transformer, numeric, categorical, categories, dimension = _load(mode)
    row = {column: (math.nan if values[column] is None else float(values[column])) for column in numeric}
    row.update({column: _category(column, values[column], categories[column]) for column in categorical})
    frame = pd.DataFrame([row], columns=numeric + categorical)

    encoded = np.asarray(transformer.transform(frame), dtype=np.float64)[0]
    if encoded.shape[0] > dimension:
        raise RuntimeError("인코딩된 벡터가 등록 차원보다 깁니다.")
    vector = np.zeros(dimension, dtype=np.float64)
    vector[: encoded.shape[0]] = encoded
    norm = float(np.linalg.norm(vector))
    if not math.isfinite(norm) or norm < 1e-12:
        raise RuntimeError("질의 벡터를 정규화할 수 없습니다.")
    return (vector / norm).tolist()


# ───────────────────────── 검색 서버 호출 ─────────────────────────


def _headers() -> dict[str, str]:
    key = os.environ.get("VEIL_SEARCH_API_KEY")
    return {"X-API-Key": key} if key else {}


@lru_cache(maxsize=1)
def _ssl_context():
    """TLS 인증서 묶음은 한 번만 읽는다. 클라이언트를 만들 때마다 읽으면 요청마다 수백 ms 가 든다."""
    return httpx.create_ssl_context()


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=transport, verify=_ssl_context())


def _non_negative(value) -> float | None:
    """검색 API 가 보고한 시간(ms). 숫자가 아니거나 음수 · 무한대면 None (화면은 대신 요청 왕복을 쓴다)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def search(vector: list[float], top_k: int, scheme: str = PLAINTEXT, dataset: str | None = None) -> dict:
    """scheme=plaintext 는 검색 API(dataset 으로 DB 선택), ckks-hec3 는 로컬 CKKS Client(heart 만)."""
    if scheme == CKKS:
        dataset_key = dataset or "heart"
        if dataset_key not in ("heart", "diabetes"):
            raise SearchUnavailable("지원하지 않는 CKKS 데이터셋입니다.")
        from . import ckks_bridge
        try:
            result = ckks_bridge.search(vector, top_k, dataset=dataset_key)
        except ckks_bridge.BridgeError as exc:
            # 암호화 검색 오류를 평문 검색으로 자동 대체하지 않는다.
            raise SearchUnavailable(str(exc)) from exc
        return {**result, "dataset": result.get("dataset") or f"{dataset_key} CKKS session",
                "server_ms": None, "round_trip_ms": result["elapsed_ms"],
                "request_bytes": None, "response_bytes": None}
    if scheme != PLAINTEXT:
        raise SearchUnavailable("지원하지 않는 검색 방식입니다.")
    url = api_url()
    if url is None:
        raise SearchUnavailable("검색 API 주소가 설정되지 않았습니다.")
    try:
        with _client(TIMEOUT_SECONDS) as client:
            started = time.perf_counter()
            response = client.post(
                f"{url}/v1/search",
                json={"scheme": "plaintext", "vector": vector, "top_k": top_k,
                      **({"dataset": dataset} if dataset else {})},
                headers=_headers(),
            )
            round_trip_ms = (time.perf_counter() - started) * 1000
    except httpx.HTTPError as exc:
        raise SearchUnavailable("검색 서버에 연결하지 못했습니다.") from exc
    if response.status_code == 409:
        try:
            code = response.json().get("error", {}).get("code")
        except (ValueError, AttributeError):
            code = None
        if code in ("dataset_changed", "dataset_reference_required", "dataset_mismatch"):
            raise SearchUnavailable("CSV로 새 DB가 등록되었습니다. 상단 또는 하단의 ‘등록 DB 검색’에서 등록본에 맞는 전처리기로 검색해 주세요.")
    if response.status_code == 404 and dataset:
        raise SearchUnavailable(f"검색 API에 {dataset} DB가 적재되어 있지 않습니다. API를 VEIL_EXTRA_DATA_DIRS로 함께 실행했는지 확인해 주세요.")
    if response.status_code == 422 and dataset:
        try:
            fields = response.json().get("error", {}).get("fields") or []
        except (ValueError, AttributeError):
            fields = []
        if any(f.get("field") == "dataset" for f in fields if isinstance(f, dict)):
            raise SearchUnavailable("검색 API가 데이터셋 선택(dataset)을 지원하지 않는 버전입니다. Medical-Search-API를 업데이트해 주세요.")
    if response.status_code != 200:
        raise SearchUnavailable(f"검색 서버가 요청을 처리하지 못했습니다 (HTTP {response.status_code}).")
    try:
        body = response.json()
        hits = [
            {"rank": int(hit["rank"]), "record_id": str(hit["record_id"]), "score": float(hit["score"])}
            for hit in body["results"]
        ]
        return {
            "hits": hits,
            "searched": int(body["searched"]),
            "encrypted": bool(body["encrypted"]),
            # 아래는 B·D 화면의 측정값. 검색 API 가 보고하지 않으면 None 으로 둔다
            "dataset": str(body["dataset"]) if body.get("dataset") else None,
            "server_ms": _non_negative(body.get("elapsed_ms")),
            "round_trip_ms": round_trip_ms,
            # 통신량은 HTTP 본문 크기다 (헤더 제외)
            "request_bytes": len(response.request.content),
            "response_bytes": len(response.content),
        }
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise SearchUnavailable("검색 서버의 응답을 해석하지 못했습니다.") from exc


# 등록 DB 정보는 화면을 열 때마다 묻지 않고 잠시 기억한다. 못 읽은 결과는 짧게만 기억한다.
_META_TTL_SECONDS = 60.0
_META_FAILURE_TTL_SECONDS = 5.0
_meta_cache: dict[tuple, tuple[float, dict | None]] = {}
_meta_lock = threading.Lock()


def dataset_info(mode=None) -> dict | None:
    """검색 API 의 등록 DB 정보 {name, records, dimension}. 닿지 않거나 형식이 다르면 None.

    화면(D 의 머리, B 의 등록 DB)에만 쓴다. 검색 자체에는 필요 없다.
    실제 연결(transport 없음)일 때만 기억해 둔다. 테스트처럼 transport 를 바꿔 끼우면 매번 묻는다.
    """
    url = api_url()
    if url is None:
        return None
    name = _mode(mode).key
    key = (url, os.environ.get("VEIL_SEARCH_API_KEY", ""), name)
    if transport is None:
        with _meta_lock:
            cached = _meta_cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    info = _fetch_dataset_info(url, name)
    if transport is None:
        ttl = _META_TTL_SECONDS if info else _META_FAILURE_TTL_SECONDS
        with _meta_lock:
            _meta_cache[key] = (time.monotonic() + ttl, info)
    return info


def _fetch_dataset_info(url: str, name: str = "heart") -> dict | None:
    """/v1/meta 의 datasets 목록에서 이 모드의 DB 를 찾는다. 목록이 없는 이전 API 면 기본 DB(dataset)를 쓴다."""
    try:
        with _client(META_TIMEOUT_SECONDS) as client:
            response = client.get(f"{url}/v1/meta", headers=_headers())
        if response.status_code != 200:
            return None
        body = response.json()
        listed = body.get("datasets")
        if isinstance(listed, list):
            dataset = next((d for d in listed if isinstance(d, dict) and d.get("name") == name), None)
            if dataset is None:
                return None
        else:
            dataset = body["dataset"]
            if name != "heart" and dataset.get("name") != name:
                return None
        return {"name": str(dataset["name"]), "records": int(dataset["records"]), "dimension": int(dataset["dimension"])}
    except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
        return None


# ───────────────────────── 화면용 결과 ─────────────────────────


def _display(field: dict, value) -> str:
    if value is None:
        return "미입력"
    if field["options"]:
        return dict(field["options"])[value]
    return format(value, "g")


def present(form: dict[str, str], values: dict, top_k: int, found: dict, mode=None) -> dict:
    """A 화면의 결과 조각(_results.html)이 그리는 모양으로 맞춘다."""
    return {
        "top_k": top_k,
        "searched": found["searched"],
        "encrypted": found["encrypted"],
        "query": {
            "inputs": [
                {
                    "key": field["key"],
                    "label": field["label"],
                    "value": form[field["key"]],  # 입력란의 글자 그대로 — 화면이 "지난 결과"인지 비교한다
                    "text": _display(field, values[field["key"]]),
                    "unit": field["unit"] if values[field["key"]] is not None else "",
                }
                for field in _mode(mode).fields
            ]
        },
        "scheme": CKKS if found.get("encrypted") else PLAINTEXT,
        "dataset_key": _mode(mode).key,
        "results": [
            {
                "rank": hit["rank"],
                "record_id": hit["record_id"],
                "score_text": f"{hit['score']:.3f}",
                "bar_pct": round(min(max(hit["score"], 0.0), 1.0) * 100, 1),
            }
            for hit in found["hits"]
        ],
    }


# ───────────────────────── B·D 화면용: 단계 상태와 측정값 ─────────────────────────

SEARCH_API_BACKEND = {
    "mode": "search-api-plaintext",
    "encrypted": False,
    "label": "평문 검색 · Medical-Search-API",
    "note": (
        "CKKS 암호화와 HE-C³ 매칭은 아직 연결되지 않았습니다. "
        "의료 속성을 이 서버에서 벡터로 바꾼 뒤 Medical-Search-API에서 평문 코사인 유사도로 검색합니다."
    ),
}

# 실제 검색 경로에서 각 단계가 한 일. 합성 데모(backend._PLAINTEXT_STATUS)와 달리
# Top-K 는 의료기관이 아니라 검색 서버가 평문 점수로 고른다.
_SEARCH_API_STATUS = {
    "preprocess": "done",
    "encrypt": "not_connected",
    "expand": "not_connected",
    "match": "substituted",
    "decrypt": "not_connected",
    "topk": "substituted",
}
_SEARCH_API_DETAIL = {
    "preprocess": "{count}개 의료 속성 · 저장된 전처리기 · {dim}D L2 정규화",
    "match": "Medical-Search-API 평문 코사인 유사도로 대체 (HE-C³ 미연결)",
    "topk": "검색 서버가 평문 점수로 골라 돌려줌 · 시간은 매칭에 포함",
}
# 목표 구조에서는 의료기관이 하는 단계지만 지금은 검색 서버가 한다. 화면의 '수행 위치'만 바꾸고
# actor 는 그대로 둔다 (B 는 actor 로 카드를 놓을 레인을 정한다).
_SEARCH_API_ACTOR_LABEL = {"topk": "검색 서버 (대체)"}


def _ms_text(ms: float | None) -> str | None:
    return None if ms is None else f"{ms:.2f} ms"


def _size_text(size: int) -> str:
    return f"{size} B" if size < 1024 else f"{size / 1024:.1f} KB"


def with_pipeline(result: dict, vector: list[float], found: dict, preprocess_ms: float, mode=None) -> dict:
    """present() 결과에 B·D 화면이 그리는 값(단계 상태 · 측정 시간 · 질의 벡터)을 더한다.

    합성 데모(backend.search)와 같은 모양이라 B·D 의 결과 조각을 그대로 쓴다. 측정값은 셋이다:
    전처리(이 서버) · 매칭(검색 API 가 보고한 계산 시간, 없으면 요청 왕복) · 요청 왕복(전송 포함).
    """
    mode = _mode(mode)
    if found.get("encrypted"):
        return _with_ckks_pipeline(result, vector, found, preprocess_ms, mode)
    server_ms = found.get("server_ms")
    round_trip_ms = found.get("round_trip_ms")
    match_ms = server_ms if server_ms is not None else round_trip_ms
    measured = {"preprocess": preprocess_ms, "match": match_ms}
    pipeline = []
    for key, actor, label, detail in STAGES:
        status = _SEARCH_API_STATUS[key]
        ms = measured.get(key)
        detail = _SEARCH_API_DETAIL.get(key, detail).format(count=mode.field_count, dim=len(vector))
        if key == "match" and server_ms is None and ms is not None:
            # 검색 API 가 계산 시간을 보고하지 않으면 전송까지 포함한 왕복 시간이라는 것을 그 자리에서 밝힌다
            detail += " · 서버 계산 시간 미보고 → 요청 왕복(전송 포함)"
        pipeline.append({
            "key": key,
            "actor": actor,
            "actor_label": _SEARCH_API_ACTOR_LABEL.get(key, ACTOR_LABEL[actor]),
            "label": label,
            "detail": detail,
            "status": status,
            "status_label": STATUS_LABEL[status],
            "ms": ms,
            "ms_text": _ms_text(ms),
        })
    total_ms = sum(ms for ms in measured.values() if ms is not None)
    # 사용자가 실제로 기다린 시간에 가까운 값: 전처리 + 요청 왕복(전송 포함). 방식 비교의 '시간'에 쓴다
    end_to_end_ms = preprocess_ms + round_trip_ms if round_trip_ms is not None else None
    request_bytes, response_bytes = found.get("request_bytes"), found.get("response_bytes")
    return {
        **result,
        "method": "plaintext",
        "method_label": "Plaintext",
        "all_connected": False,
        "backend": SEARCH_API_BACKEND,
        "dataset": {"name": found.get("dataset") or "등록 DB", "records": found["searched"]},
        "query": {
            **result["query"],
            "vector": vector,
            "vector_text": [f"{x:.3f}" for x in vector],
            "dim": len(vector),
        },
        "pipeline": pipeline,
        "timing": {
            # 단계 합계: 전처리(이 서버) + 매칭(검색 API 계산 시간, 보고가 없으면 요청 왕복)
            "total_ms": total_ms,
            "total_text": _ms_text(total_ms),
            "server_measured": server_ms is not None,
            "round_trip_ms": round_trip_ms,
            "round_trip_text": _ms_text(round_trip_ms),
            "end_to_end_ms": end_to_end_ms,
            "end_to_end_text": _ms_text(end_to_end_ms),
        },
        "transfer": (
            {"request_bytes": request_bytes, "response_bytes": response_bytes,
             "text": f"요청 본문 {_size_text(request_bytes)} · 응답 본문 {_size_text(response_bytes)}"}
            if request_bytes is not None and response_bytes is not None else None
        ),
    }


def _with_ckks_pipeline(result: dict, vector: list[float], found: dict, preprocess_ms: float, mode) -> dict:
    """로컬 CKKS Client/Server 경로. Go Client 전체 실행 시간만 잰다 (단계별 시간은 따로 재지 않는다)."""
    cli_ms = float(found["elapsed_ms"])
    stage_details = {
        "preprocess": f"{mode.field_count}개 의료 속성 → 저장된 전처리기 → {len(vector)}D L2 정규화",
        "encrypt": "로컬 Go Client: CKKS 질의 암호화 · 별도 시간 미측정",
        "expand": "CKKS 평가 서버: 암호문 확장 · 별도 시간 미측정",
        "match": "CKKS 평가 서버: HE-Cossim · 별도 시간 미측정",
        "decrypt": "로컬 Go Client: 점수 복호화 · 별도 시간 미측정",
        "topk": "로컬 Go Client: Top-K 정렬 · 별도 시간 미측정",
    }
    stages = []
    for key, actor, label, _detail in STAGES:
        ms = preprocess_ms if key == "preprocess" else None
        stages.append({
            "key": key, "actor": actor, "actor_label": ACTOR_LABEL[actor],
            "label": label, "detail": stage_details[key], "status": "done",
            "status_label": STATUS_LABEL["done"], "ms": ms, "ms_text": _ms_text(ms),
        })
    stages.append({
        "key": "ckks_cli_total", "actor": "client", "actor_label": "로컬 Go Client",
        "label": "CKKS 전체 실행", "detail": "질의 암호화·HTTP 왕복·HE 계산·복호화·Top-K 포함",
        "status": "done", "status_label": STATUS_LABEL["done"], "ms": cli_ms, "ms_text": _ms_text(cli_ms),
    })
    total = preprocess_ms + cli_ms
    return {
        **result, "method": "he_c3", "method_label": "CKKS · HE-Cossim", "all_connected": True,
        "backend": {"mode": "ckks-local-cli", "encrypted": True, "label": "CKKS Client/Server (로컬)",
                    "note": "실제 CKKS 검색; 개별 단계 시간은 미측정"},
        "dataset": {"name": found.get("dataset") or f"{mode.name} CKKS session", "records": found["searched"]},
        "query": {**result["query"], "vector": vector, "vector_text": [f"{x:.3f}" for x in vector], "dim": len(vector)},
        "pipeline": stages,
        "timing": {"total_ms": total, "total_text": _ms_text(total), "server_measured": False,
                   "round_trip_ms": cli_ms, "round_trip_text": _ms_text(cli_ms),
                   "end_to_end_ms": total, "end_to_end_text": _ms_text(total), "time_kind": "local_cli_wall_time"},
        "transfer": None,
    }
