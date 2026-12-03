"""Opt-in /ckks browser demo; existing plaintext routes remain untouched."""
from __future__ import annotations

from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path

from . import ckks_bridge, heart_fields, heart_query

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).resolve().parent / "templates")


def _context(form: dict, result=None, error=None, field_errors=None):
    ready, reason = ckks_bridge.readiness()
    return {
        "form": form, "result": result, "error": error,
        "field_errors": field_errors or {}, "ready": ready, "readiness": reason,
        "groups": heart_fields.groups(), "topk_options": heart_query.TOP_K_OPTIONS,
    }


@router.get("/ckks", response_class=HTMLResponse)
def ckks_page(request: Request):
    form = {**heart_fields.form_values(example=True), "top_k": heart_query.DEFAULT_TOP_K}
    return templates.TemplateResponse(
        request=request, name="ckks/page.html", context=_context(form)
    )


@router.post("/ckks/search", response_class=HTMLResponse)
async def ckks_search(request: Request):
    # HTML form-urlencoded inputs. Limit text body; no uploads and no binary data.
    body = await request.body()
    if len(body) > 8192:
        return templates.TemplateResponse(
            request=request, name="ckks/page.html", status_code=413,
            context=_context({**heart_fields.form_values(example=True), "top_k": 5}, error="요청이 너무 큽니다."),
        )
    try:
        parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=32)
    except (UnicodeDecodeError, ValueError):
        parsed = {}
    data = {key: values[-1] for key, values in parsed.items()}
    form, values, top_k, errors = heart_query.parse(data)
    display_form = {**form, "top_k": top_k}
    result = None
    message = None
    status = 200
    if errors:
        message, status = "입력값을 확인해 주세요.", 422
    else:
        try:
            vector = await run_in_threadpool(heart_query.vectorize, values)
            found = await run_in_threadpool(ckks_bridge.search, vector, top_k)
            result = heart_query.present(form, values, top_k, found)
            result["elapsed_ms"] = found["elapsed_ms"]
        except (ckks_bridge.BridgeError, RuntimeError) as exc:
            message, status = str(exc), 503
        except Exception:
            # Fail closed. Do not expose internal file paths or secret-key details.
            message, status = "암호화 검색 처리에 실패했습니다. 서버 로그를 확인하세요.", 500
    return templates.TemplateResponse(
        request=request, name="ckks/page.html", status_code=status,
        context=_context(display_form, result=result, error=message, field_errors=errors),
    )
