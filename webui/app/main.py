"""Blind-Match 의료 유사 기록 검색 — UI 시안 서버 (FastAPI + Jinja2).

실행 (Blind-Match 폴더에서):
    webui/.venv/Scripts/python -m uvicorn app.main:app --app-dir webui --reload --port 8123

화면 흐름
    GET  /                                    단계형 가이드(C)로 이동
    GET  /drafts                              시안 목록 (C · D)
    GET  /drafts/{c|d}?dataset=heart|diabetes  데이터셋 모드별 질의 화면 (?state=legacy 는 합성 데이터 데모)
    POST /drafts/{key}/search                  기존 데모 검색 결과 HTML 조각
    POST /drafts/{c|d}/heart-search            의료 속성 질의 → 모드의 전처리기 → 검색 결과 HTML 조각
                                              (본문의 dataset 으로 heart 13개 · diabetes 15개를 고른다.
                                               D 는 단계 상태와 측정 시간까지 그린다)
    POST /drafts/{key}/records/{id}/access     상세 기록 HTML 조각 (_record.html)

같은 기능의 JSON API 는 /api/* 에 있다 (/api/docs 참고).
"""
from __future__ import annotations

import asyncio
import mimetypes
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import TemplateNotFound

from . import backend, enrollment, heart_query, modes

# Windows 는 레지스트리(HKCR\.js)의 Content Type 을 mimetypes 가 그대로 쓴다. 이 값이 text/plain 인 PC 에서는
# 브라우저가 .js 실행을 거부해 화면 스크립트(검색 · 모드 전환 · DB 등록)가 모두 멈추므로 여기서 고정한다.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"

app = FastAPI(title="Blind-Match UI 시안", docs_url="/api/docs", redoc_url=None)
app.mount("/datasets", enrollment.create_app(), name="datasets")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATE_DIR)

DRAFTS = {
    "c": {
        "key": "c",
        "letter": "C",
        "name": "단계형 가이드",
        "tagline": "한 번에 한 단계씩 따라가는 1단 구성",
    },
    "d": {
        "key": "d",
        "letter": "D",
        "name": "벤치마크 콘솔",
        "tagline": "방식별 결과와 측정값을 비교하는 대시보드",
    },
}


# 13개 속성 실검색(Medical-Search-API)을 그리는 결과 조각. B·D 는 합성 데모와 같은 조각을 쓴다.
HEART_RESULTS = {
    "c": "drafts/c/_heart_results.html",
    "d": "drafts/d/_results.html",
}
# 단계 상태 · 측정 시간까지 보여 주는 시안
PIPELINE_DRAFTS = ("d",)


def asset(path: str) -> str:
    """정적 파일 URL. 수정 시각을 붙여 브라우저 캐시를 무효화한다."""
    file = STATIC_DIR / path
    version = int(file.stat().st_mtime) if file.exists() else 0
    return f"/static/{path}?v={version}"


templates.env.globals["asset"] = asset
# 개발용 전환 막대(shared/_devbar.html)가 모든 화면에서 쓰는 목록
DEVBAR_GLOBALS = {
    "devbar_drafts": list(DRAFTS.values()),
    "devbar_modes": [{"key": m.key, "name": m.name, "count": m.field_count} for m in modes.MODES.values()],
}
templates.env.globals.update(DEVBAR_GLOBALS)


def _draft_ready(key: str) -> bool:
    return (TEMPLATE_DIR / "drafts" / key / "page.html").exists()


def _run_search(data: dict) -> tuple[dict, dict | None, dict | None, int]:
    """입력 검증 후 검색. (form, result, error, HTTP 상태)를 돌려준다."""
    form, field_errors = backend.parse_form(data)
    if field_errors:
        return form, None, {"message": "입력값을 확인해 주세요.", "fields": field_errors}, 422
    try:
        result = backend.search(form)
    except backend.SearchError as exc:
        return form, None, {"message": str(exc), "fields": {}}, exc.status
    return form, result, None, 200


def _with_links(result: dict | None, access_prefix: str) -> dict | None:
    """결과 행마다 상세 기록 요청 URL과 DOM id 를 붙인다."""
    if result is not None:
        for item in result["results"]:
            item["access_url"] = f"{access_prefix}/{item['record_id']}/access"
            item["dom_id"] = f"record-{item['record_id']}"
    return result


def _draft_context(key: str, form=None, result=None, error=None) -> dict:
    return {
        "draft": DRAFTS[key],
        "drafts": list(DRAFTS.values()),
        "meta": backend.meta(),
        "form": form if form is not None else backend.default_form(),
        "result": result,
        "error": error,
        "urls": {
            "home": "/",
            "archive": "/drafts",
            "page": f"/drafts/{key}",
            "empty": f"/drafts/{key}?state=empty",
            "search": f"/drafts/{key}/search",
            "heart_search": f"/drafts/{key}/heart-search",
        },
    }


async def _read_json(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


async def _mock_delay(data: dict) -> None:
    """로딩 상태를 눈으로 확인하기 위한 개발용 지연 (요청의 mock_delay_ms, 최대 5초)."""
    try:
        ms = int(data.get("mock_delay_ms") or 0)
    except (TypeError, ValueError):
        ms = 0
    if ms > 0:
        await asyncio.sleep(min(ms, 5000) / 1000)


def _not_found(message: str) -> HTMLResponse:
    return HTMLResponse(f'<p role="alert">{message}</p>', status_code=404)


# ───────────────────────── 화면 ─────────────────────────


@app.get("/")
def home():
    return RedirectResponse("/drafts/c", status_code=307)


@app.get("/drafts", response_class=HTMLResponse)
def draft_archive(request: Request):
    drafts = [{**DRAFTS[key], "ready": _draft_ready(key)} for key in DRAFTS]
    return templates.TemplateResponse(
        request=request, name="index.html",
        context={"drafts": drafts, "meta": backend.meta(), "modes": _mode_links("c", modes.get(None))},
    )


def _uses_legacy(key: str, state: str | None, mode: modes.Mode) -> bool:
    """합성 데이터 데모를 그릴지. 검색이 켜져 있지 않거나 ?state=legacy 일 때."""
    return state in ("legacy", "legacy-empty") or not heart_query.enabled(mode)


def _mode_links(key: str, current: modes.Mode) -> list[dict]:
    return [
        {"key": m.key, "name": m.name, "count": m.field_count, "dim": m.default_dim,
         "href": f"/drafts/{key}?dataset={m.key}", "current": m.key == current.key,
         "ready": heart_query.enabled(m)}
        for m in modes.MODES.values()
    ]


@app.get("/drafts/{key}", response_class=HTMLResponse)
def draft_page(request: Request, key: str, state: str | None = None, dataset: str | None = None):
    if key not in DRAFTS:
        return _not_found("없는 시안입니다.")
    if not _draft_ready(key):
        return _not_found(f"시안 {DRAFTS[key]['letter']} 는 아직 준비 중입니다.")
    mode = modes.get(dataset)
    legacy = _uses_legacy(key, state, mode)
    if not legacy:
        # 벤치마크 콘솔(D)은 바로 실행해 볼 수 있게 예시 값으로 채운다
        form = {**mode.form_values(example=key in PIPELINE_DRAFTS), "top_k": heart_query.DEFAULT_TOP_K,
                "scheme": heart_query.default_scheme(mode), "dataset": mode.key}
        context = _heart_context(key, form, mode=mode)
    elif state in ("empty", "legacy-empty"):
        context = _draft_context(key)
    else:
        form, result, error, _ = _run_search(backend.default_form())
        context = _draft_context(key, form, _with_links(result, f"/drafts/{key}/records"), error)
        context["initial_example"] = True
    if legacy:
        # 합성 데모의 '입력 초기화'는 데모 안에 머문다
        context["urls"]["empty"] = f"/drafts/{key}?state=legacy-empty"
    context.setdefault("mode", mode)
    context.setdefault("mode_links", _mode_links(key, mode))
    context["legacy"] = legacy
    name = "drafts/c/legacy.html" if legacy and key == "c" else f"drafts/{key}/page.html"
    return templates.TemplateResponse(request=request, name=name, context=context)


def _heart_context(key: str, form: dict, result=None, error=None, mode: modes.Mode | None = None) -> dict:
    mode = mode or modes.get(form.get("dataset"))
    context = _draft_context(key, form, result, error)
    context["mode"] = mode
    context["mode_links"] = _mode_links(key, mode)
    context["heart_fields"] = mode.fields
    context["heart_groups"] = mode.groups()
    context["heart_search"] = key in HEART_RESULTS and heart_query.enabled(mode)
    context["ckks_available"] = mode.ckks
    context["heart_dim"] = heart_query.dimension(mode) or mode.default_dim
    context["urls"]["page"] = f"/drafts/{key}?dataset={mode.key}"
    context["urls"]["empty"] = f"/drafts/{key}?dataset={mode.key}&state=empty"
    if key in PIPELINE_DRAFTS and context["heart_search"]:
        # D 는 검색 전 · 오류 뒤에도 등록 DB 와 벡터 차원을 실제 값으로 보여 준다 (닿지 않으면 None).
        context["heart_dataset"] = heart_query.dataset_info(mode)
    return context


async def _heart_search(request: Request, key: str) -> HTMLResponse:
    """의료 속성 질의 → 모드의 전처리기로 벡터화 → 검색. 시안별 결과 조각으로 응답한다."""
    data = await _read_json(request)
    mode = modes.get(data.get("dataset"))
    if not heart_query.enabled(mode):
        return _not_found(f"{mode.name} 모드의 검색이 연결되지 않았습니다.")
    form, values, top_k, field_errors = heart_query.parse(data, mode)
    result = error = None
    status = 200
    if field_errors:
        message = field_errors.get("scheme") or "입력값을 확인해 주세요."
        error, status = {"message": message, "fields": field_errors}, 422
    else:
        try:
            # 전처리기 적재(처음 한 번)는 질의 한 건의 전처리 시간이 아니므로 측정 전에 끝낸다
            await run_in_threadpool(heart_query.warm_up, mode)
            started = time.perf_counter()
            vector = await run_in_threadpool(heart_query.vectorize, values, mode)
            preprocess_ms = (time.perf_counter() - started) * 1000
            found = await run_in_threadpool(heart_query.search, vector, top_k, form["scheme"], mode.key)
            result = heart_query.present(form, values, top_k, found, mode)
            if key in PIPELINE_DRAFTS:
                result = heart_query.with_pipeline(result, vector, found, preprocess_ms, mode)
        except heart_query.SearchUnavailable as exc:
            error, status = {"message": str(exc), "fields": {}}, 502
        except RuntimeError:
            error, status = {"message": "입력값을 질의 벡터로 바꾸지 못했습니다. 이 모드의 전처리기를 확인해 주세요.", "fields": {}}, 500
    context = _heart_context(key, {**form, "top_k": top_k}, result, error, mode=mode)
    return templates.TemplateResponse(
        request=request, name=HEART_RESULTS[key], context=context, status_code=status
    )


@app.post("/drafts/c/heart-search", response_class=HTMLResponse)
async def heart_search_c(request: Request):
    """C 단계형 가이드의 실제 의료 특징 검색 (heart 13개 · diabetes 15개)."""
    return await _heart_search(request, "c")


@app.post("/drafts/d/heart-search", response_class=HTMLResponse)
async def heart_search_d(request: Request):
    """D 벤치마크 콘솔: 단계별 시간 · 통신량까지 측정한다."""
    return await _heart_search(request, "d")


@app.post("/drafts/{key}/search", response_class=HTMLResponse)
async def draft_search(request: Request, key: str):
    if key not in DRAFTS or not _draft_ready(key):
        return _not_found("없는 시안입니다.")
    data = await _read_json(request)
    await _mock_delay(data)
    form, result, error, status = _run_search(data)
    context = _draft_context(key, form, _with_links(result, f"/drafts/{key}/records"), error)
    return templates.TemplateResponse(
        request=request, name=f"drafts/{key}/_results.html", context=context, status_code=status
    )


@app.post("/drafts/{key}/records/{record_id}/access", response_class=HTMLResponse)
async def draft_record_access(request: Request, key: str, record_id: str):
    if key not in DRAFTS or not _draft_ready(key):
        return _not_found("없는 시안입니다.")
    await _mock_delay(await _read_json(request))
    try:
        access = backend.request_access(record_id)
        status = 200 if access["granted"] else 403
    except KeyError:
        access = backend.unknown_record(record_id)
        status = 404
    context = {**_draft_context(key), "access": access}
    return templates.TemplateResponse(
        request=request, name=f"drafts/{key}/_record.html", context=context, status_code=status
    )


# ───────────────────────── JSON API ─────────────────────────


@app.get("/api/meta")
def api_meta():
    return backend.meta()


@app.post("/api/search")
async def api_search(request: Request):
    data = await _read_json(request)
    await _mock_delay(data)
    form, result, error, status = _run_search(data)
    if error is not None:
        return JSONResponse({"error": error, "form": form}, status_code=status)
    return _with_links(result, "/api/records")


@app.post("/api/records/{record_id}/access")
def api_record_access(record_id: str):
    try:
        access = backend.request_access(record_id)
    except KeyError:
        return JSONResponse(backend.unknown_record(record_id), status_code=404)
    return JSONResponse(access, status_code=200 if access["granted"] else 403)


@app.get("/api/access-log")
def api_access_log():
    return {"requester": backend.REQUESTER, "entries": backend.ACCESS_LOG}


@app.get("/healthz")
def healthz():
    return {"ok": True, "backend": backend.BACKEND_INFO["mode"], "records": len(backend.RECORDS)}


# 템플릿 안의 include 가 빠졌을 때 원인을 바로 알 수 있게 한다
@app.exception_handler(TemplateNotFound)
async def template_not_found(request: Request, exc: TemplateNotFound):
    return HTMLResponse(f'<p role="alert">템플릿이 없습니다: {exc.name}</p>', status_code=500)

# CKKS standalone test page; normal A/B/C/D routes remain unchanged.
from .ckks_routes import router as ckks_router, templates as ckks_templates
ckks_templates.env.globals.update(DEVBAR_GLOBALS)
app.include_router(ckks_router)
