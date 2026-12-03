#!/usr/bin/env python3
"""Version-tolerant CKKS integration for CyperCare Interface A/C (and B/D if supported).

Unlike v1, does NOT depend on private lines inside heart_query.with_pipeline.
Original API/search/preprocessor functions are wrapped rather than overwritten.
All patches validated in memory; local backups before writing anything.
Run from: ~/CyperCare/Interface- (the script infers the directory).
"""
from __future__ import annotations

import datetime
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = "CYPERCARE_CKKS_INTEGRATION_V2"
updates: dict[Path, str] = {}


def read(rel: str) -> str:
    p = ROOT / rel
    if not p.is_file():
        raise RuntimeError(f"Missing {rel}. Previous /ckks bridge and integration ZIP must be extracted first")
    return updates.get(p, p.read_text(encoding="utf-8"))


def save(rel: str, content: str) -> None:
    updates[ROOT / rel] = content


def replace(rel: str, old: str, new: str, required: bool = True) -> bool:
    s = read(rel)
    n = s.count(old)
    if n != 1:
        if required:
            raise RuntimeError(f"Unrecognized local {rel}: expected 1 match, found {n} for {old[:100]!r}")
        return False
    save(rel, s.replace(old, new, 1))
    return True


def optional(rel: str, old: str, new: str) -> None:
    replace(rel, old, new, required=False)


WRAPPERS = r'''
# CYPERCARE_CKKS_INTEGRATION_V2: local trusted Python backend is the CKKS key-holding client.
_cypercare_original_enabled = enabled
_cypercare_original_parse = parse
_cypercare_original_search = search
_cypercare_original_present = present


def default_scheme() -> str:
    # Preserve existing plaintext workflow if its API is explicitly configured.
    if api_url():
        return "plaintext"
    from . import ckks_bridge
    return "ckks-hec3" if ckks_bridge.readiness()[0] else "plaintext"


def enabled() -> bool:
    # Keep original plaintext availability, and enable the 13-field UI for
    # a valid local CKKS session even when the plaintext API is not configured.
    if _cypercare_original_enabled():
        return True
    from . import ckks_bridge
    return ckks_bridge.readiness()[0]


def parse(data: dict):
    form, values, top_k, errors = _cypercare_original_parse(data)
    scheme = str(data.get("scheme") or default_scheme()).strip()
    if scheme not in ("plaintext", "ckks-hec3"):
        errors["scheme"] = "검색 방식을 선택하세요."
    form["scheme"] = scheme
    return form, values, top_k, errors


def search(vector: list[float], top_k: int, scheme: str = "plaintext") -> dict:
    if scheme == "plaintext":
        return _cypercare_original_search(vector, top_k)
    if scheme != "ckks-hec3":
        raise SearchUnavailable("지원하지 않는 검색 방식입니다.")
    from . import ckks_bridge
    try:
        result = ckks_bridge.search(vector, top_k)
    except ckks_bridge.BridgeError as exc:
        # Explicit CKKS failure: NEVER silently fall back to plaintext.
        raise SearchUnavailable(str(exc)) from exc
    return {
        **result, "dataset": "Heart CKKS session", "server_ms": None,
        "round_trip_ms": result["elapsed_ms"],
        "request_bytes": None, "response_bytes": None,
    }


def present(form, values, top_k, found):
    result = _cypercare_original_present(form, values, top_k, found)
    result["scheme"] = "ckks-hec3" if found.get("encrypted") else "plaintext"
    return result


if "with_pipeline" in globals():
    _cypercare_original_with_pipeline = with_pipeline

    def with_pipeline(result, vector, found, preprocess_ms):
        if not found.get("encrypted"):
            return _cypercare_original_with_pipeline(result, vector, found, preprocess_ms)
        # The local bridge measures the WHOLE Go subprocess. It does NOT
        # separately measure server-side HE, encryption, network or decryption.
        cli_ms = float(found["elapsed_ms"])
        stage_details = {
            "preprocess": "13개 의료 속성 → 저장된 Heart 전처리기 → 32D L2 정규화",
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
                "status_label": STATUS_LABEL["done"], "ms": ms,
                "ms_text": f"{ms:.2f} ms" if ms is not None else None,
            })
        stages.append({
            "key": "ckks_cli_total", "actor": "client", "actor_label": "로컬 Go Client",
            "label": "CKKS 전체 실행", "detail": "질의 암호화·HTTP 왕복·HE 계산·복호화·Top-K 포함",
            "status": "done", "status_label": STATUS_LABEL["done"],
            "ms": cli_ms, "ms_text": f"{cli_ms:.2f} ms",
        })
        total = preprocess_ms + cli_ms
        return {
            **result, "method": "he_c3", "method_label": "CKKS · HE-Cossim",
            "all_connected": True,
            "backend": {"mode": "ckks-local-cli", "encrypted": True,
                "label": "CKKS Client/Server (로컬)", "note": "실제 CKKS 검색; 개별 단계 시간은 미측정"},
            "dataset": {"name": "Heart CKKS session", "records": found["searched"]},
            "query": {**result["query"], "vector": vector,
                      "vector_text": [f"{x:.3f}" for x in vector], "dim": len(vector)},
            "pipeline": stages,
            "timing": {"total_ms": total, "total_text": f"{total:.2f} ms",
                       "server_measured": False, "round_trip_ms": cli_ms,
                       "round_trip_text": f"{cli_ms:.2f} ms",
                       "end_to_end_ms": total, "end_to_end_text": f"{total:.2f} ms",
                       "time_kind": "local_cli_wall_time"},
            "transfer": None,
        }
'''


def install():
    main = read("webui/app/main.py")
    hq = read("webui/app/heart_query.py")
    if MARK in main or MARK in hq:
        print("Already integrated (v2). No changes needed.")
        return
    if "CYPERCARE_INTEGRATED_CKKS_V1" in main:
        print("Already integrated by v1; no new patch necessary.")
        return
    if "from .ckks_routes import router as ckks_router" not in main:
        raise RuntimeError("/ckks bridge not installed. Run python3 tools/install_ckks_ui.py")
    for p in ["webui/app/ckks_bridge.py", "webui/app/templates/shared/_ckks_scheme.html",
              "webui/app/static/shared/ckks-mode.css"]:
        read(p)
    for token in ["def enabled()", "def parse(", "def search(", "def present(", "def api_url("]:
        if token not in hq:
            raise RuntimeError(f"Your heart_query.py is missing {token}; cannot safely integrate")

    hqpath = "webui/app/heart_query.py"
    save(hqpath, hq.rstrip() + "\n\n" + WRAPPERS.strip() + "\n")

    mp = "webui/app/main.py"
    # Add mode to the initial form for correct radio selection.
    replace(mp, '"top_k": heart_query.DEFAULT_TOP_K}',
            '"top_k": heart_query.DEFAULT_TOP_K, "scheme": heart_query.default_scheme()}')
    original_search = "await run_in_threadpool(heart_query.search, vector, top_k)"
    s = read(mp)
    n = s.count(original_search)
    if not (1 <= n <= 4):
        raise RuntimeError("Expected Heart search call(s) in main.py; found " + str(n))
    save(mp, s.replace(original_search,
        'await run_in_threadpool(heart_query.search, vector, top_k, form.get("scheme", "plaintext"))'))
    modern = "PIPELINE_DRAFTS" in main and "HEART_RESULTS" in main
    if modern:
        optional(mp, '    context["heart_search"] = key in HEART_RESULTS and heart_query.enabled()\n',
            '''    context["heart_search"] = key in HEART_RESULTS and heart_query.enabled()
    if context["heart_search"]:
        from . import ckks_bridge
        ready, _ = ckks_bridge.readiness()
        context["meta"]["methods"] = [
            {**m, "label": "CKKS · HE-Cossim", "role": "암호화 유사도 검색", "available": ready}
            if m["key"] == "he_c3" else m for m in context["meta"]["methods"]
        ]
''')
        optional(mp, '        context["heart_dataset"] = heart_query.dataset_info()\n',
            '''        context["heart_dataset"] = heart_query.dataset_info()
        if context["heart_dataset"] is None:
            from . import ckks_bridge
            ready, _ = ckks_bridge.readiness()
            if ready:
                import json as _json
                info = _json.loads((ckks_bridge.state_dir() / "session.json").read_text(encoding="utf-8"))
                context["heart_dataset"] = {"name": "Heart CKKS session", "dimension": 32,
                                            "records": len(info["record_ids"])}
''')
    save(mp, read(mp).rstrip() + f"\n# {MARK}\n")

    # A and C are available on both older and newer Interface branches.
    screens = ["a", "c"] + (["b", "d"] if modern else [])
    css = '''<link rel="stylesheet" href="{{ asset('shared/ckks-mode.css') }}">\n'''
    fragment = '{% include "shared/_ckks_scheme.html" %}'
    for key in screens:
        page = f"webui/app/templates/drafts/{key}/page.html"
        replace(page, "</head>", css + "</head>")
        save(page, read(page).rstrip() + f"\n{{# {MARK} #}}\n")
    replace("webui/app/templates/drafts/a/page.html", '      <div class="form__run">',
            '      <div class="form__run">\n        {% if heart_search %}' + fragment + '{% endif %}')
    replace("webui/app/templates/drafts/c/page.html", '            <div class="count" role="radiogroup"',
            '            {% if heart_search %}' + fragment + '{% endif %}\n            <div class="count" role="radiogroup"')
    optional("webui/app/templates/drafts/a/page.html", "평문 기준 검색 · 암호화 미연결", "평문 / CKKS 검색 선택 가능 · 로컬 연구용")
    optional("webui/app/templates/drafts/c/page.html", "평문 검색 연결 · 암호화 미연결", "평문 / CKKS 검색 선택 가능")
    optional("webui/app/templates/drafts/a/page.html", "입력값은 이 서버에서 벡터로 바뀐 뒤 검색 서버로 전송됩니다. 암호화는 아직 적용되지 않았습니다.", "검색 방식을 선택하세요. CKKS 모드에서는 로컬 Go Client가 암호화해 전송합니다.")
    optional("webui/app/templates/drafts/c/page.html", "현재 검색은 평문 코사인 유사도 기반이며, CKKS 암호화는 아직 적용되지 않았습니다.", "검색 방식을 선택하세요. CKKS 모드에서는 암호화된 Query를 평가 서버로 전송합니다.")

    # Mark chosen mode as stale when the user changes it after a search.
    optional("webui/app/templates/drafts/a/_results.html", 'data-top-k="{{ result.top_k }}"', 'data-top-k="{{ result.top_k }}" data-scheme="{{ result.scheme | default(\'plaintext\') }}"')
    optional("webui/app/templates/drafts/c/_heart_results.html", 'data-heart-top-k="{{ result.top_k }}"', 'data-heart-top-k="{{ result.top_k }}" data-heart-scheme="{{ result.scheme | default(\'plaintext\') }}"')
    optional("webui/app/static/drafts/a/extra.js", '      topK: sheet.dataset.topK\n', '      topK: sheet.dataset.topK,\n      scheme: sheet.dataset.scheme || "plaintext"\n')
    optional("webui/app/static/drafts/a/extra.js", '      searched.topK !== form.elements.top_k.value ||\n', '      searched.topK !== form.elements.top_k.value ||\n      searched.scheme !== (form.elements.scheme && form.elements.scheme.value || "plaintext") ||\n')
    optional("webui/app/static/drafts/c/heart.js", "    var stale = current.get('top_k') !== snapshot.dataset.heartTopK ||", "    var stale = current.get('scheme') !== (snapshot.dataset.heartScheme || 'plaintext') ||\n      current.get('top_k') !== snapshot.dataset.heartTopK ||")

    # C formerly described every search as plaintext, even when CKKS succeeded.
    cresult = "webui/app/templates/drafts/c/_heart_results.html"
    optional(cresult, '입력값은 클라이언트에서 벡터화하고, 서버에서 평문 코사인 유사도를 계산했어요.', "{{ '클라이언트에서 CKKS 질의를 암호화하고, 서버에서 HE-Cossim을 수행한 뒤 클라이언트가 복호화했어요.' if result.encrypted else '입력값은 클라이언트에서 벡터화하고, 서버에서 평문 코사인 유사도를 계산했어요.' }}")
    optional(cresult, '<p class="panel__aside">암호화 검색은 아직 연결 전</p>', '<p class="panel__aside">{{ "CKKS 암호화 검색 완료" if result.encrypted else "암호화 검색은 아직 연결 전" }}</p>')
    optional(cresult, '등록 기록 {{ result.searched }}건과 평문으로 비교했어요', '등록 기록 {{ result.searched }}건을 {{ "암호문" if result.encrypted else "평문" }}으로 비교했어요')
    optional(cresult, '<li class="stage stage--not_connected">', '<li class="stage stage--{{ \'done\' if result.encrypted else \'not_connected\' }}">')
    optional(cresult, '<span class="heart-node heart-node--off" aria-hidden="true">○</span>', '<span class="heart-node heart-node--{{ \'done\' if result.encrypted else \'off\' }}" aria-hidden="true">{{ "✓" if result.encrypted else "○" }}</span>')
    optional(cresult, 'CKKS / Blind-Match 암호화 검색은 아직 연결 전이에요', '{{ "CKKS 계산·복호화·Top-K 완료" if result.encrypted else "CKKS / Blind-Match 암호화 검색은 아직 연결 전이에요" }}')
    optional(cresult, '<span class="tag tag--not_connected">미연결</span>', '<span class="tag tag--{{ \'done\' if result.encrypted else \'not_connected\' }}">{{ "완료" if result.encrypted else "미연결" }}</span>')
    optional(cresult, '<span class="tech__text">향후 BlindMatchCore 연동 예정</span>', '<span class="tech__text">{{ "BlindMatchCore · Go CKKS Client/Server" if result.encrypted else "향후 BlindMatchCore 연동 예정" }}</span>')
    optional(cresult, '<span class="tech__text">Medical-Search-API · Cosine Similarity</span>', '<span class="tech__text">{{ "CKKS Server · HE-Cossim" if result.encrypted else "Medical-Search-API · Cosine Similarity" }}</span>')
    optional(cresult, '지금은 연구용 공개 데이터의 평문 검색 결과이며 실제 의료 진단에 사용하지 않습니다.', '지금은 연구용 공개 데이터의 {{ "CKKS 암호화" if result.encrypted else "평문" }} 검색 결과이며 실제 의료 진단에 사용하지 않습니다.')

    if modern:
        replace("webui/app/templates/drafts/b/page.html", '        <fieldset class="topk">', '        {% if heart_fields %}' + fragment + '{% endif %}\n        <fieldset class="topk">')
        replace("webui/app/templates/drafts/d/page.html", '          <div class="query__group">\n            <fieldset class="fs">\n              <legend class="fs__legend">방식</legend>', '          <div class="query__group">\n            {% if heart %}' + fragment + '{% else %}\n            <fieldset class="fs">\n              <legend class="fs__legend">방식</legend>')
        replace("webui/app/templates/drafts/d/page.html", '            </fieldset>\n\n            <div class="run">', '            </fieldset>\n            {% endif %}\n\n            <div class="run">')
        optional("webui/app/templates/drafts/b/page.html", "평문 검색 실행", "선택 방식으로 검색 실행")
        optional("webui/app/templates/drafts/b/page.html", "평문 검색 · Medical-Search-API", "검색 방식 선택 가능 · CKKS / 평문")
        optional("webui/app/templates/drafts/d/page.html", "평문 검색 · Medical-Search-API", "검색 방식 선택 가능 · CKKS / 평문")
        for key in ("b", "d"):
            p = f"webui/app/templates/drafts/{key}/_results.html"
            optional(p, 'data-heart-top-k="{{ result.top_k }}"', 'data-heart-top-k="{{ result.top_k }}" data-heart-scheme="{{ result.scheme | default(\'plaintext\') }}"')
        optional("webui/app/static/shared/heart-stale.js", "    var stale = String(current.get('top_k')) !== snapshot.getAttribute('data-heart-top-k') ||", "    var stale = String(current.get('scheme')) !== (snapshot.getAttribute('data-heart-scheme') || 'plaintext') ||\n      String(current.get('top_k')) !== snapshot.getAttribute('data-heart-top-k') ||")
        optional("webui/app/templates/drafts/b/_results.html", "(전처리 + {{ '서버 계산' if result.timing.server_measured else '요청 왕복' }})", "(전처리 + {{ 'Go Client 전체 실행' if result.encrypted else ('서버 계산' if result.timing.server_measured else '요청 왕복') }})")
        optional("webui/app/templates/drafts/d/_results.html", "전처리(이 서버)와 매칭({{ '검색 API가 보고한 계산 시간' if result.timing.server_measured else '요청 왕복, 전송 포함' }})의 합", "전처리와 {{ 'Go CKKS Client 전체 실행' if result.encrypted else ('검색 API가 보고한 계산 시간' if result.timing.server_measured else '요청 왕복, 전송 포함') }}의 합")
        optional("webui/app/templates/drafts/d/_results.html", " · 요청 왕복 {{ result.timing.round_trip_text }}(전송 포함)", " · {{ 'Go Client 실행' if result.encrypted else '요청 왕복' }} {{ result.timing.round_trip_text }}")

    # Validate Python syntax before writing any existing files.
    for p, content in updates.items():
        if p.suffix == ".py":
            compile(content, str(p), "exec")

    backup = ROOT / ".ckks-ui-backup" / ("v2-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup.mkdir(parents=True, exist_ok=False)
    for target in updates:
        saved = backup / target.relative_to(ROOT)
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, saved)
    ignore = ROOT / ".gitignore"
    prior = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
    additions = [i for i in ("/.ckks-ui-backup/", "*.before_ckks", "__pycache__/") if i not in prior]
    if additions:
        ignore.write_text(prior.rstrip() + "\n" + "\n".join(additions) + "\n", encoding="utf-8")
    for target, content in updates.items():
        target.write_text(content, encoding="utf-8")
    print(f"CKKS integration v2 complete: updated {len(updates)} existing files.")
    print("Backups:", backup)
    print("UI now supports CKKS mode in A/C" + ("/B/D" if modern else ". B/D await newer UI routes"))
    print("Server: 8300 · Interface: 8123 · no plaintext fallback on CKKS failure")


if __name__ == "__main__":
    try:
        install()
    except Exception as exc:
        sys.exit(f"ERROR: {exc}. Integration stopped before changing existing source files.")
