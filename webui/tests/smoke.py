"""시안 스모크 테스트 — 서버를 띄우지 않고 TestClient 로 확인한다.

사용 (Blind-Match 폴더에서):
    webui/.venv/Scripts/python webui/tests/smoke.py          # 준비된 시안 전부
    webui/.venv/Scripts/python webui/tests/smoke.py d        # 지정한 시안만 (c · d)

실패가 하나라도 있으면 종료 코드 1.
"""
from __future__ import annotations

import json
import os
import re
import sys
import warnings
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
# Starlette 1.x 가 TestClient 용 httpx 를 httpx2 로 바꾸라고 알리는 경고 — 동작에는 영향 없음
warnings.filterwarnings("ignore", message=".*starlette.testclient.*")

from fastapi.testclient import TestClient  # noqa: E402

from app import backend, ckks_bridge, heart_fields, heart_query, modes  # noqa: E402
from app.main import DRAFTS, STATIC_DIR, TEMPLATE_DIR, app  # noqa: E402

EXAMPLE = backend.default_form()
EXPECTED_TOP3 = [("P023", "0.971"), ("P104", "0.923"), ("P056", "0.881")]

client = TestClient(app)
failures: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("  ok    " if condition else "  FAIL  ") + message)
    if not condition:
        failures.append(message)


def check_api() -> None:
    print("[공통] 서버와 JSON API")
    home = client.get("/", follow_redirects=False)
    check(home.status_code == 307 and home.headers.get("location") == "/drafts/c", "GET / → 시안 C 로 이동")
    check(set(DRAFTS) == {"c", "d"}, "시안은 C · D 두 개만 남김")
    for gone in ("a", "b"):
        check(client.get(f"/drafts/{gone}").status_code == 404, f"시안 {gone.upper()} 는 제거됨 → 404")
        check(not (TEMPLATE_DIR / "drafts" / gone).exists() and not (STATIC_DIR / "drafts" / gone).exists(),
              f"시안 {gone.upper()} 템플릿 · 정적 파일 삭제")
    archive = client.get("/drafts")
    check(archive.status_code == 200 and all(f'href="/drafts/{key}"' in archive.text for key in DRAFTS), "목록에서 C·D 열기")
    check(all(f'href="/drafts/{key}?dataset={m}"' in archive.text for key in DRAFTS for m in modes.MODES),
          "목록에서 시안마다 데이터셋 모드(heart · diabetes) 바로 열기")
    check(client.get("/healthz").json().get("ok") is True, "GET /healthz")
    for path in ("/static/shared/bm.js", "/static/shared/devbar.js", "/datasets/static/app.js"):
        kind = client.get(path).headers.get("content-type", "")
        check(kind.startswith("text/javascript"), f"{path} 는 text/javascript (Windows 레지스트리 값과 무관)")
    # 맨 위 탭 메뉴와 데이터셋 전환은 모든 화면에 있다 (목록 링크와 하단 막대는 없다)
    for path in ("/drafts", "/drafts/c", "/drafts/d?dataset=diabetes", "/drafts/c?state=legacy", "/ckks"):
        html = client.get(path).text
        check('class="gnav"' in html and 'class="gnav__modes"' in html and "bm-devbar" not in html
              and html.index('class="gnav"') < html.index("</header>")
              and "/static/shared/devbar.css" in html, f"{path}: 맨 위 탭 메뉴 + 데이터셋 전환")
        check(not re.search(r'class="gnav__tab" href="/drafts\?', html), f"{path}: 탭 메뉴에 목록 링크 없음")
    diabetes_bar = client.get("/drafts/d?dataset=diabetes").text
    check('href="/drafts/d?dataset=heart"' in diabetes_bar and 'href="/datasets/register?dataset=diabetes"' in diabetes_bar
          and re.search(r'href="/drafts/d\?dataset=diabetes"[^>]*aria-current="true"', diabetes_bar) is not None,
          "막대의 모드 전환은 지금 화면을 다른 모드로 열고, 다른 화면 링크는 지금 모드를 유지")
    ckks = client.get("/ckks").text
    check('href="/drafts/c?dataset=diabetes"' in ckks, "CKKS(심장질환 전용) 화면의 당뇨 전환은 C 당뇨 화면으로")
    for path in ("/datasets/?dataset=diabetes", "/datasets/register?dataset=diabetes"):
        html = client.get(path).text
        check('src="/static/shared/devbar.js"' in html and 'id="ds-switch"' in html, f"{path}: 막대 스크립트와 데이터셋 선택")

    meta = client.get("/api/meta").json()
    check([f["key"] for f in meta["features"]] == ["age", "resting_bp", "cholesterol", "max_hr"], "meta.features 4개")

    res = client.post("/api/search", json=EXAMPLE)
    body = res.json()
    got = [(r["record_id"], r["score_text"]) for r in body.get("results", [])]
    check(res.status_code == 200 and got == EXPECTED_TOP3, f"예시 질의 Top-3 = 제안서 예시 ({got})")
    check([s["status"] for s in body["pipeline"]] == ["done", "not_connected", "not_connected", "substituted", "not_connected", "done"], "pipeline 상태 (mock)")

    check(client.post("/api/search", json={**EXAMPLE, "age": "abc"}).status_code == 422, "잘못된 입력 → 422")
    check(client.post("/api/search", json={**EXAMPLE, "method": "he_c3"}).status_code == 501, "미연결 방식 → 501")
    check(client.post("/api/records/P023/access").status_code == 200, "P023 열람 허용 → 200")
    check(client.post("/api/records/P056/access").status_code == 403, "P056 열람 제한 → 403")
    check(client.post("/api/records/P999/access").status_code == 404, "없는 기록 → 404")


def check_draft(key: str) -> None:
    letter = DRAFTS[key]["letter"]
    print(f"[시안 {letter}] {DRAFTS[key]['name']}")
    base = TEMPLATE_DIR / "drafts" / key
    for name in ("page.html", "_results.html", "_record.html"):
        check((base / name).exists(), f"templates/drafts/{key}/{name} 존재")
    check((STATIC_DIR / "drafts" / key / "style.css").exists(), f"static/drafts/{key}/style.css 존재")
    if not (base / "page.html").exists():
        return

    legacy_query = ""
    page = client.get(f"/drafts/{key}{legacy_query}")
    html = page.text
    check(page.status_code == 200, "전체 페이지 → 200")
    check('lang="ko"' in html, 'html lang="ko"')
    check('name="viewport"' in html, "viewport meta")
    check(f"/static/drafts/{key}/style.css?v=" in html, "style.css 를 asset() 으로 연결")
    check("/static/shared/bm.js" in html, "공용 bm.js 연결")
    check("data-bm-search" in html and "data-bm-target" in html, "검색 폼 data-bm-search / data-bm-target")
    check(f'action="/drafts/{key}/search"' in html, "검색 폼 action = urls.search")
    check("{{" not in html and "{%" not in html, "렌더링되지 않은 템플릿 문법 없음")
    for f in backend.FEATURES:
        check(f'name="{f.key}"' in html, f"입력 필드 name={f.key}")
        check(f.label in html, f"라벨 '{f.label}'")
    check('name="top_k"' in html, "Top-K 선택 name=top_k")
    if key in ("c", "d"):
        check(backend.BACKEND_INFO["label"] in html, "합성 데모 백엔드 표시")
    for record_id, score in EXPECTED_TOP3:
        check(record_id in html and score in html, f"초기 결과에 {record_id} {score}")
    check("진단" in html, "유사도 ≠ 진단 고지 문구")
    access_url = f"/drafts/{key}/records/P023/access"
    tag = re.search(r'<[^>]*data-bm-access="%s"[^>]*>' % re.escape(access_url), html)
    check(tag is not None, "상세 기록 요청 버튼 (data-bm-access)")
    target = re.search(r'data-bm-target="#([^"]+)"', tag.group(0)) if tag else None
    check(bool(target) and f'id="{target.group(1)}"' in html, "상세 기록 버튼의 data-bm-target 영역이 페이지에 있음")
    check(len(re.findall(r'data-bm-access="', html)) == 3, "결과 행마다 상세 기록 요청 버튼 (3개)")

    empty = client.get(f"/drafts/{key}?state=empty")
    check(empty.status_code == 200 and "P023" not in empty.text, "빈 상태 페이지 (결과 없음)")
    if key in ("c", "d"):
        check("data-bm-search" in empty.text, "빈 상태에도 검색 폼")

    frag = client.post(f"/drafts/{key}/search", json=EXAMPLE)
    check(frag.status_code == 200 and "P023" in frag.text and "0.971" in frag.text, "검색 조각 → 200, 결과 포함")
    check("<html" not in frag.text.lower() and "<body" not in frag.text.lower(), "검색 조각은 문서 전체가 아님")

    five = backend.search({**EXAMPLE, "top_k": 5})["results"]
    frag5 = client.post(f"/drafts/{key}/search", json={**EXAMPLE, "top_k": "5"})
    check(frag5.status_code == 200 and all(r["record_id"] in frag5.text for r in five), "Top-5 검색 조각에 5건")

    bad = client.post(f"/drafts/{key}/search", json={**EXAMPLE, "age": "abc"})
    check(bad.status_code == 422 and "입력값을 확인" in bad.text, "잘못된 입력 → 422, 오류 메시지 표시")
    check("숫자를 입력하세요" in bad.text, "필드별 오류 메시지 표시")
    check('data-bm-invalid="age"' in bad.text, '오류 조각에 data-bm-invalid="age"')
    check('role="alert"' in bad.text, '오류 조각에 role="alert"')

    unavailable = client.post(f"/drafts/{key}/search", json={**EXAMPLE, "method": "he_c3"})
    check(unavailable.status_code == 501 and "연결되지 않았습니다" in unavailable.text, "미연결 방식 → 501, 안내 표시")

    record = backend.BY_ID["P023"]
    ok = client.post(f"/drafts/{key}/records/P023/access", json={})
    check(ok.status_code == 200 and all(str(v) in ok.text for v in record.values.values()), "P023 상세 기록 조각 (값 4개 표시)")
    check("<html" not in ok.text.lower(), "상세 기록 조각은 문서 전체가 아님")
    denied = client.post(f"/drafts/{key}/records/P056/access", json={})
    check(denied.status_code == 403 and "권한" in denied.text, "P056 → 403, 권한 없음 표시")
    missing = client.post(f"/drafts/{key}/records/P999/access", json={})
    check(missing.status_code == 404 and "존재하지 않는" in missing.text, "없는 기록 → 404 표시")


def check_mode_fields(html: str, mode: modes.Mode) -> None:
    keys = [field["key"] for field in mode.fields]
    others = [field["key"] for other in modes.MODES.values() if other.key != mode.key
              for field in other.fields if field["key"] not in keys]
    check(all(f'name="{key}"' in html for key in keys) and not any(f'name="{key}"' in html for key in others)
          and 'name="num"' not in html and 'name="readmitted"' not in html,
          f"{mode.key}: 결과 레이블을 뺀 {len(keys)}개 파이프라인 입력만 그림")


def write_preprocessor_fixture(folder: Path, mode: modes.Mode) -> None:
    """공개 데이터 다운로드 없이 운영 전처리기(Medical-Data-Pipeline)와 같은 입력 계약의 모델을 만든다."""
    import joblib
    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline, make_pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    folder.mkdir(parents=True, exist_ok=True)
    numeric = [field["key"] for field in mode.fields if not field["options"]]
    categorical = [field["key"] for field in mode.fields if field["options"]]
    examples = mode.form_values(example=True)
    columns = {key: [float(examples[key]) + i for i in range(8)] for key in numeric}
    for field in mode.fields:
        if field["options"]:
            values = [value for value, _ in field["options"]]
            if field["key"] == "thal":
                values = [str(float(value)) for value in values] + [heart_query.MISSING]
            # pandas 는 diabetes 의 "None" 을 결측으로 읽고 파이프라인은 __MISSING__ 범주로 학습한다
            values = [heart_query.MISSING if value == "None" else value for value in values]
            columns[field["key"]] = [values[i % len(values)] for i in range(8)]
    transformer = ColumnTransformer([
        ("numeric", make_pipeline(SimpleImputer(strategy="median"), StandardScaler()), numeric),
        ("categorical", Pipeline([("encode", OneHotEncoder(sparse_output=False, handle_unknown="ignore"))]), categorical),
    ]).fit(pd.DataFrame(columns))
    joblib.dump(transformer, folder / "preprocessor.joblib")
    (folder / "metadata.json").write_text(json.dumps({
        "dataset": mode.key, "numeric_columns": numeric, "categorical_columns": categorical,
        "padded_dimension": mode.default_dim,
    }), encoding="utf-8")


def check_preprocessor_refresh(folder: Path) -> None:
    """전처리 산출물을 다시 만들면 서버 재시작 없이 새 전처리기로 질의를 변환한다."""
    print("[공통] 전처리기 갱신 반영")
    import joblib

    mode = modes.MODES["diabetes"]
    write_preprocessor_fixture(folder, mode)
    with patch.dict(os.environ, {"VEIL_DIABETES_PIPELINE_DIR": str(folder)}):
        _, values, _, errors = heart_query.parse({**mode.form_values(example=True), "top_k": "5"}, mode)
        check(not errors, "예시 입력 검증 통과")
        before = heart_query.vectorize(values, mode)
        path = folder / "preprocessor.joblib"
        transformer = joblib.load(path)
        transformer.named_transformers_["numeric"].steps[-1][1].mean_ += 100
        joblib.dump(transformer, path)
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        after = heart_query.vectorize(values, mode)
    check(before != after, "갱신된 preprocessor.joblib 를 다시 읽음 (이전 캐시 재사용 안 함)")


def check_mode_search(key: str, mode: modes.Mode, dirs: dict[str, Path]) -> None:
    """데이터셋 모드별 C·D 실검색을 로컬 전처리기와 가짜 Medical-Search-API 로 확인한다."""
    print(f"[시안 {key.upper()} · {mode.key}] {mode.name} 검색 (검색 API 연결)")
    import httpx

    requests: list[httpx.Request] = []
    seen: list[dict] = []
    db = {"heart": ("uci-heart-test", 283), "diabetes": ("uci-diabetes-test", 101746)}
    db_name, db_records = db[mode.key]
    prefix = "H" if mode.key == "heart" else "D"

    def meta_body(dimension=None):
        return {"dataset": {"name": "uci-heart-test", "records": 283, "dimension": 32},
                "datasets": [
                    {"name": "heart", "records": 283, "dimension": 32, "default": True},
                    {"name": "diabetes", "records": 101746, "dimension": dimension or 64, "default": False},
                ] if mode.key == "diabetes" or dimension is None else [
                    {"name": "heart", "records": 283, "dimension": dimension, "default": True}]}

    def fake_api(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/v1/meta":
            return httpx.Response(200, json=meta_body())
        requests.append(request)
        body = json.loads(request.content)
        seen.append(body)
        hits = [{"rank": i, "record_id": f"{prefix}{i:05d}", "score": 1 - i / 10} for i in range(1, body["top_k"] + 1)]
        return httpx.Response(200, json={"encrypted": False, "searched": db_records, "results": hits,
                                         "dataset": db_name, "elapsed_ms": 0.25})

    path = f"/drafts/{key}/heart-search"
    page_url = f"/drafts/{key}?dataset={mode.key}"
    example = {**mode.form_values(example=True), "top_k": "5", "dataset": mode.key}
    env = {
        "VEIL_SEARCH_API_URL": "http://search.test",
        "VEIL_SEARCH_API_KEY": "test-key",
        "VEIL_PIPELINE_DIR": str(dirs["heart"]),
        "VEIL_DIABETES_PIPELINE_DIR": str(dirs["diabetes"]),
    }
    with patch.dict(os.environ, env), patch.object(heart_query, "transport", httpx.MockTransport(fake_api)):
        heart_query.dataset_info.cache_clear() if hasattr(heart_query.dataset_info, "cache_clear") else None
        page = client.get(page_url)
        check(page.status_code == 200 and f'action="{path}"' in page.text, "검색 폼이 켜짐")
        check(f'<input type="hidden" name="dataset" value="{mode.key}">' in page.text, "폼이 데이터셋 모드를 함께 보냄")
        check("검색 API 연결 대기" not in page.text, "연결 대기 문구가 남지 않음")
        check('data-bm-target="#results"' in page.text and "/static/shared/bm.js" in page.text, "공용 검색 스크립트와 결과 영역 연결")
        check("ds-pick" in page.text and "/static/shared/mode-switch.css" in page.text
              and all(f'href="/drafts/{key}?dataset={m}"' in page.text for m in modes.MODES)
              and re.search(rf'href="/drafts/{key}\?dataset={mode.key}"[^>]*aria-current="page"', page.text) is not None,
              "데이터셋 모드 전환 (현재 모드 표시)")
        check(f"{mode.field_count}개 속성" in page.text, f"모드 안내에 속성 {mode.field_count}개 표시")
        check(re.search(r'class="gnav__status"[^>]*>.*?연결', page.text) is not None
              and backend.BACKEND_INFO["label"] not in page.text, "개발용 상태 막대에 모드 · 검색 연결 표시")
        check_mode_fields(page.text, mode)
        ckks_choice = 'value="ckks-hec3"' in page.text
        check(ckks_choice == mode.ckks, "CKKS 선택지는 CKKS 세션이 있는 heart 모드에만" if mode.ckks
              else "diabetes 모드에는 CKKS 선택지 없음 (평문만)")

        if key == "d":
            check("data-heart-form" in page.text and "/static/shared/heart-stale.js" in page.text,
                  "지난 검색 안내 스크립트 연결")
            first = mode.fields[0]
            check(f'value="{first["example"]}"' in page.text, "바로 실행할 수 있게 예시 값으로 채워 둠")
            check(f"{db_records:,}" in page.text, "검색 전에도 검색 API 의 모드별 등록 DB 크기를 표시 (/v1/meta datasets)")
            check(f"{mode.default_dim}<span" in page.text, f"D 특징 차원 {mode.default_dim}")
            legacy = client.get(f"{page_url}&state=legacy")
            check(legacy.status_code == 200 and f'action="/drafts/{key}/search"' in legacy.text
                  and "P023" in legacy.text, "API 연결 후에도 합성 데이터 데모를 열 수 있음")
            check(f'href="/drafts/d?state=legacy-empty"' in legacy.text, "D 합성 데모 초기화는 데모 안에 머묾")
        if key == "c":
            check("P023" not in page.text and f'href="/drafts/c?dataset={mode.key}&amp;state=empty"' in page.text,
                  "C 실검색 화면은 검색 전 상태에서 열림 (초기화는 모드 유지)")
            legacy = client.get(f"{page_url}&state=legacy")
            check(legacy.status_code == 200 and 'action="/drafts/c/search"' in legacy.text
                  and "P023" in legacy.text and backend.BACKEND_INFO["label"] in legacy.text,
                  "API 연결 후에도 C 합성 데모를 열 수 있음")

        frag = client.post(path, json=example)
        check(frag.status_code == 200 and f"{prefix}00001" in frag.text and "0.900" in frag.text, "검색 조각 → 200, 결과 표시")
        check("<html" not in frag.text.lower() and "<body" not in frag.text.lower(), "실검색 응답은 HTML 조각")
        check(all(f"{prefix}{i:05d}" in frag.text for i in range(1, 6)) and f"{prefix}00006" not in frag.text,
              "Top-5 결과를 모두 표시")
        check("data-bm-access" not in frag.text, "상세 기록 조회가 없는 실검색에는 요청 버튼이 없음")
        if key == "c":
            check(f"의료 특징 {mode.field_count}개를 {mode.default_dim}차원" in frag.text,
                  f"C 처리 과정: {mode.field_count}개 → {mode.default_dim}차원")
            check(f"{db_records:,}" in frag.text and "상세 의료 기록 조회" in frag.text, "C 결과에 모드 등록 기록 수와 안내")
        if key == "d":
            check("평문 대체" in frag.text and "미연결" in frag.text and "0.25 ms" in frag.text,
                  "단계 상태(평문 대체 · 미연결)와 검색 API 가 보고한 계산 시간 표시")
            check("data-heart-query=" in frag.text and "data-heart-stale" in frag.text, "지난 검색 비교용 값과 안내 자리")
            check(db_name in frag.text, "검색 API 의 등록 DB 이름 표시")
            check(f"{mode.field_count}개 의료 속성" in frag.text and f"{mode.default_dim}D" in frag.text,
                  "D 전처리 단계에 모드의 속성 수 · 차원 표시")
            check(re.search(r"요청 본문 [\d.]+ (B|KB) · 응답 본문 [\d.]+ (B|KB)", frag.text) is not None,
                  "D 방식 비교에 통신량(본문 크기) 표시")
            check("검색 서버 (대체)" in frag.text, "D Top-K 수행 위치를 검색 서버로 표시")
        sent = seen[-1] if seen else {}
        vector = sent.get("vector", [])
        check(bool(requests) and requests[0].method == "POST" and requests[0].url.path == "/v1/search",
              "Medical-Search-API 검색 경로 호출")
        check(bool(requests) and requests[0].headers.get("X-API-Key") == "test-key", "설정된 검색 API 키 전달")
        check(sent.get("scheme") == "plaintext" and sent.get("top_k") == 5 and sent.get("dataset") == mode.key,
              f"검색 서버에 scheme·top_k·dataset={mode.key} 전달")
        check(len(vector) == mode.default_dim and abs(sum(x * x for x in vector) - 1) < 1e-9,
              f"{mode.default_dim}차원 L2 정규화 벡터 전달 ({mode.key} 전처리기)")
        check(not (set(sent) - {"scheme", "vector", "top_k", "dataset"}), "원본 의료 속성은 검색 서버로 보내지 않음")

        if mode.key == "heart":
            changed = client.post(path, json={**example, "thal": "7"})
            check(changed.status_code == 200 and seen[-1]["vector"] != vector,
                  "thal 값이 벡터에 반영됨 (전처리기 범주 표기와 일치)")
            optional = client.post(path, json={**example, "ca": "", "thal": ""})
            check(optional.status_code == 200, "선택 입력(ca·thal)을 비워도 검색")
            bad_input = {**example, "age": "abc", "sex": "9", "chol": ""}
            bad_keys = "age,chol,sex"
            # heart 질의를 diabetes 로 보내면 diabetes 필수 입력이 비어 있어 거절된다
            cross = client.post(path, json={**example, "dataset": "diabetes"})
            check(cross.status_code == 422 and "time_in_hospital" in cross.text, "모드마다 필수 입력이 따로 검증됨")
        else:
            changed = client.post(path, json={**example, "A1Cresult": "Norm"})
            check(changed.status_code == 200 and seen[-1]["vector"] != vector, "A1Cresult 값이 벡터에 반영됨")
            none = client.post(path, json={**example, "max_glu_serum": "None", "A1Cresult": ""})
            check(none.status_code == 200, "검사 안 함(None) · 미입력도 결측 범주로 검색")
            zero = client.post(path, json={**example, "number_inpatient": 0})
            check(zero.status_code == 200, "숫자 0 도 값으로 받음")
            bad_input = {**example, "age": "abc", "insulin": "Maybe", "num_medications": ""}
            bad_keys = "age,num_medications,insulin"
            fake_hits = [{"rank": i, "record_id": f"D{i:05d}", "score": 0.9 - i * .01} for i in range(1, 6)]
            with patch.object(ckks_bridge, "search", return_value={
                "hits": fake_hits, "searched": 1004, "encrypted": True,
                "elapsed_ms": 50.0, "dataset": "Diabetes CKKS sample",
            }) as go_search:
                ckks = client.post(path, json={**example, "scheme": "ckks-hec3"})
            check(ckks.status_code == 200 and "D00001" in ckks.text and "1,004" in ckks.text,
                  "Diabetes CKKS 64D 샘플 검색 결과 표시 (Go Client는 테스트용 mock)")
            check(go_search.call_count == 1 and go_search.call_args.kwargs.get("dataset") == "diabetes"
                  and len(go_search.call_args.args[0]) == 64,
                  "CKKS 요청에 Diabetes 64D 벡터/모드 전달")
            with patch.object(ckks_bridge, "search", side_effect=ckks_bridge.BridgeError("CKKS sample not ready")):
                failed_ckks = client.post(path, json={**example, "scheme": "ckks-hec3"})
            check(failed_ckks.status_code == 502 and "CKKS sample not ready" in failed_ckks.text,
                  "CKKS 실패 시 평문 자동 대체 없이 오류 반환")

        request_count = len(seen)
        bad = client.post(path, json=bad_input)
        check(bad.status_code == 422 and f'data-bm-invalid="{bad_keys}"' in bad.text, "잘못된 입력 → 422, 필드 표시")
        check(len(seen) == request_count, "유효하지 않은 입력은 검색 API에 전송하지 않음")

        with patch.object(heart_query, "transport", httpx.MockTransport(lambda request: httpx.Response(503))):
            down = client.post(path, json=example)
            if key == "d":
                quiet = client.get(page_url)
                check(quiet.status_code == 200 and f'action="{path}"' in quiet.text,
                      "등록 DB 정보(/v1/meta)를 못 읽어도 화면은 열림")
        check(down.status_code == 502 and 'role="alert"' in down.text, "검색 서버 오류 → 502 안내")

        missing_db = httpx.MockTransport(lambda request: httpx.Response(
            404, json={"detail": {"code": "dataset_not_found", "message": "no"}}))
        with patch.object(heart_query, "transport", missing_db):
            nodb = client.post(path, json=example)
        check(nodb.status_code == 502 and "VEIL_EXTRA_DATA_DIRS" in nodb.text,
              "검색 API 에 이 모드의 DB 가 없으면 설정 방법 안내")

        if key == "d":
            def reply_with(elapsed):
                def handler(request: httpx.Request) -> httpx.Response:
                    if request.url.path == "/v1/meta":
                        return httpx.Response(200, json=meta_body())
                    hits = [{"rank": 1, "record_id": f"{prefix}00001", "score": 0.9}]
                    body = {"encrypted": False, "searched": db_records, "results": hits}
                    if elapsed is not None:
                        body["elapsed_ms"] = elapsed
                    return httpx.Response(200, json=body)
                return handler

            for elapsed, label in ((None, "보고 없음"), (-50, "음수"), (True, "참/거짓")):
                with patch.object(heart_query, "transport", httpx.MockTransport(reply_with(elapsed))):
                    older = client.post(path, json=example)
                check(older.status_code == 200 and f"{prefix}00001" in older.text and "서버 계산 시간 미보고" in older.text
                      and "-50" not in older.text,
                      f"검색 API 계산 시간이 쓸 수 없는 값({label})이면 요청 왕복으로 대신하고 그렇다고 표시")

            wrong = 16
            with patch.object(heart_query, "transport", httpx.MockTransport(
                    lambda request: httpx.Response(200, json=meta_body(wrong)))):
                mismatch = client.get(page_url)
            check("맞지 않습니다" in mismatch.text and f"{wrong}" in mismatch.text,
                  "D: 전처리기와 등록 DB 의 차원이 다르면 경고")
    check(client.post(path, json=example).status_code == 404, "API 주소가 없으면 검색 경로도 닫힘")


def main() -> int:
    keys = [k.lower() for k in sys.argv[1:]] or [
        k for k in DRAFTS if (TEMPLATE_DIR / "drafts" / k / "page.html").exists()
    ]
    unknown = [k for k in keys if k not in DRAFTS]
    if unknown:
        print(f"없는 시안: {unknown}")
        return 2
    with patch.dict(os.environ, {"VEIL_SEARCH_API_URL": ""}), TemporaryDirectory() as temporary_dir:
        check_api()
        for key in keys:
            check_draft(key)
        dirs = {m.key: Path(temporary_dir) / m.key for m in modes.MODES.values()}
        for m in modes.MODES.values():
            write_preprocessor_fixture(dirs[m.key], m)
        for key in dict.fromkeys(keys):
            for m in modes.MODES.values():
                check_mode_search(key, m, dirs)
        check_preprocessor_refresh(Path(temporary_dir) / "refresh")
    print()
    if failures:
        print(f"실패 {len(failures)}건")
        for message in failures:
            print(f"  - {message}")
        return 1
    print("모두 통과" + ("" if keys else " (준비된 시안 없음 — 공통 항목만 검사)"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
