#!/usr/bin/env python3
"""Integrate already-tested local CKKS bridge into the existing A/B/C/D Interface UI.

- Does not overwrite any app source from a ZIP; patches the user's current files.
- All required source patterns are checked BEFORE modifications are written.
- Creates timestamped backups outside of Git-tracked paths.
- Safe to run a second time.
"""
from __future__ import annotations

import datetime as dt
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "webui/app"
MARK = "CYPERCARE_INTEGRATED_CKKS_V1"
changes: dict[Path, str] = {}


def work(path: str) -> str:
    full = ROOT / path
    if not full.is_file():
        raise RuntimeError(f"Missing {path}. Check your Interface- checkout and extract the ZIP first.")
    return full.read_text(encoding="utf-8")


def put(path: str, old: str, new: str, *, count: int = 1) -> None:
    s = changes.get(ROOT / path, work(path))
    if s.count(old) != count:
        raise RuntimeError(f"Unexpected {path}: expected {count} occurrence(s), found {s.count(old)} of: {old[:110]!r}")
    changes[ROOT / path] = s.replace(old, new)


def transform(path: str, callback) -> None:
    s = changes.get(ROOT / path, work(path))
    changes[ROOT / path] = callback(s)


def marker(path: str, syntax: str) -> None:
    p = ROOT / path
    s = changes.get(p, work(path))
    changes[p] = s.rstrip() + "\n" + syntax.replace("{}", MARK) + "\n"


def install():
    must_exist = [
        'webui/app/ckks_bridge.py', 'webui/app/ckks_routes.py',
        'webui/app/main.py', 'webui/app/heart_query.py',
        'webui/app/templates/shared/_ckks_scheme.html',
        'webui/app/static/shared/ckks-mode.css',
    ]
    for path in must_exist:
        work(path)
    main_path = 'webui/app/main.py'
    main_src = work(main_path)
    if MARK in main_src:
        print('Already integrated CKKS into existing UI. No changes needed.')
        return
    if 'from .ckks_routes import router as ckks_router' not in main_src:
        raise RuntimeError('Existing /ckks web bridge is not installed. Run python3 tools/install_ckks_ui.py first.')

    hq = 'webui/app/heart_query.py'
    old = '''def enabled() -> bool:
    """검색 서버 주소와 전처리기가 둘 다 있어야 검색을 켠다."""
    folder = pipeline_dir()
    return bool(api_url()) and (folder / "preprocessor.joblib").is_file() and (folder / "metadata.json").is_file()
'''
    new = '''def enabled() -> bool:
    """Show real Heart UI when EITHER plaintext API or local CKKS Client is ready."""
    folder = pipeline_dir()
    if not (folder / "preprocessor.joblib").is_file() or not (folder / "metadata.json").is_file():
        return False
    if api_url():
        return True
    from . import ckks_bridge
    return ckks_bridge.readiness()[0]


def default_scheme() -> str:
    """Prefer the original plaintext API when configured; otherwise local CKKS."""
    if api_url():
        return "plaintext"
    from . import ckks_bridge
    return "ckks-hec3" if ckks_bridge.readiness()[0] else "plaintext"
'''
    put(hq, old, new)
    put(hq,
        '    return form, values, top_k, errors\n',
        '''    scheme = str(data.get("scheme") or default_scheme()).strip()
    if scheme not in ("plaintext", "ckks-hec3"):
        errors["scheme"] = "검색 방식을 선택하세요."
    form["scheme"] = scheme
    return form, values, top_k, errors
''')
    put(hq,
        '''def search(vector: list[float], top_k: int) -> dict:
    url = api_url()
''',
        '''def search(vector: list[float], top_k: int, scheme: str = "plaintext") -> dict:
    if scheme == "ckks-hec3":
        from . import ckks_bridge
        try:
            found = ckks_bridge.search(vector, top_k)
        except ckks_bridge.BridgeError as exc:
            # Never fall back to plaintext if CKKS setup/search fails.
            raise SearchUnavailable(str(exc)) from exc
        return {
            **found, "dataset": "Heart CKKS session", "server_ms": None,
            # This is local subprocess wall time, not evaluation-server-only latency.
            "round_trip_ms": found["elapsed_ms"],
            "request_bytes": None, "response_bytes": None,
        }
    if scheme != "plaintext":
        raise SearchUnavailable("지원하지 않는 검색 방식입니다.")
    url = api_url()
''')
    put(hq,
        '''        "encrypted": found["encrypted"],
        "query": {''',
        '''        "encrypted": found["encrypted"],
        "scheme": "ckks-hec3" if found["encrypted"] else "plaintext",
        "query": {''')
    put(hq,
        '''    server_ms = found.get("server_ms")
    round_trip_ms = found.get("round_trip_ms")
''',
        '''    if found.get("encrypted"):
        # CKKS bridge exposes a CLI wall-time total only. Do not pretend to
        # separately measure HE server, encryption, network, or decryption.
        cli_ms = found["elapsed_ms"]
        stages = []
        details = {
            "preprocess": "저장된 Heart 전처리기로 13개 속성을 32D 단위 벡터로 변환",
            "encrypt": "로컬 Go CKKS Client에서 질의 암호화 (별도 시간 미측정)",
            "expand": "평가기 서버에서 암호문 슬롯 확장 (별도 시간 미측정)",
            "match": "평가기 서버에서 HE-Cossim 계산 (서버 단독 시간 미측정)",
            "decrypt": "로컬 Go CKKS Client에서 결과 복호화 (별도 시간 미측정)",
            "topk": "로컬 Go CKKS Client에서 Top-K 정렬 (별도 시간 미측정)",
        }
        for key, actor, label, _ in STAGES:
            ms = preprocess_ms if key == "preprocess" else None
            stages.append({
                "key": key, "actor": actor, "actor_label": ACTOR_LABEL[actor],
                "label": label, "detail": details[key], "status": "done",
                "status_label": STATUS_LABEL["done"], "ms": ms, "ms_text": _ms_text(ms),
            })
        # An explicit measured row: stage-level timings are unavailable, but
        # the Go CLI wall time is measurable and includes its HTTP round-trip.
        stages.append({
            "key": "ckks_cli_total", "actor": "client", "actor_label": "로컬 Go Client",
            "label": "CKKS 전체 실행 측정", "detail": "Query 암호화 · HTTP 전송 · 서버 HE 연산 · 복호화 · Top-K 포함",
            "status": "done", "status_label": STATUS_LABEL["done"],
            "ms": cli_ms, "ms_text": _ms_text(cli_ms),
        })
        total = preprocess_ms + cli_ms
        return {
            **result, "method": "he_c3", "method_label": "CKKS · HE-Cossim",
            "all_connected": True,
            "backend": {"mode": "ckks-local-cli", "encrypted": True,
                "label": "CKKS Client/Server (로컬)",
                "note": "실제 CKKS 연산 성공. 개별 단계별 시간은 측정하지 않았습니다."},
            "dataset": {"name": "Heart CKKS session", "records": found["searched"]},
            "query": {**result["query"], "vector": vector,
                "vector_text": [f"{x:.3f}" for x in vector], "dim": len(vector)},
            "pipeline": stages,
            "timing": {"total_ms": total, "total_text": _ms_text(total),
                "server_measured": False, "round_trip_ms": cli_ms,
                "round_trip_text": _ms_text(cli_ms),
                "end_to_end_ms": total, "end_to_end_text": _ms_text(total),
                "time_kind": "local_cli_wall_time"},
            "transfer": None,
        }
    server_ms = found.get("server_ms")
    round_trip_ms = found.get("round_trip_ms")
''')
    marker(hq, '# {}')

    mp = 'webui/app/main.py'
    put(mp,
        '"top_k": heart_query.DEFAULT_TOP_K}',
        '"top_k": heart_query.DEFAULT_TOP_K, "scheme": heart_query.default_scheme()}')
    # Current main has one generic A/B/C/D handler. Older main has two explicit handlers.
    old_search = 'await run_in_threadpool(heart_query.search, vector, top_k)'
    s = work(mp)
    if s.count(old_search) not in (1, 2):
        raise RuntimeError('Cannot find existing Heart search handlers in main.py.')
    put(mp, old_search,
        'await run_in_threadpool(heart_query.search, vector, top_k, form.get("scheme", "plaintext"))',
        count=s.count(old_search))
    # Dataset banner on B/D: if no plaintext API, read enrollment metadata locally.
    if 'PIPELINE_DRAFTS' in s:
        put(mp,
            '    context["heart_search"] = key in HEART_RESULTS and heart_query.enabled()\n',
            '''    context["heart_search"] = key in HEART_RESULTS and heart_query.enabled()
    if context["heart_search"]:
        # The D benchmark's method table must not claim local HE-Cossim is unimplemented.
        from . import ckks_bridge
        ckks_ready, _ = ckks_bridge.readiness()
        context["meta"]["methods"] = [
            {**method, "label": "CKKS · HE-Cossim", "role": "암호화 유사도 검색",
             "available": ckks_ready} if method["key"] == "he_c3" else method
            for method in context["meta"]["methods"]
        ]
''')
        put(mp,
            '        context["heart_dataset"] = heart_query.dataset_info()\n',
            '''        context["heart_dataset"] = heart_query.dataset_info()
        if context["heart_dataset"] is None:
            from . import ckks_bridge
            ready, _reason = ckks_bridge.readiness()
            if ready:
                import json as _json
                info = _json.loads((ckks_bridge.state_dir() / "session.json").read_text(encoding="utf-8"))
                context["heart_dataset"] = {"name": "Heart CKKS session", "dimension": 32,
                                            "records": len(info["record_ids"])}
''')
    marker(mp, '# {}')

    scheme_inc = '{% include "shared/_ckks_scheme.html" %}'
    linkcss = '<link rel="stylesheet" href="{{ asset(\'shared/ckks-mode.css\') }}">\n'
    templates = ['a', 'b', 'c', 'd']
    for key in templates:
        path = f'webui/app/templates/drafts/{key}/page.html'
        put(path, '</head>', linkcss + '</head>')
    # A: one click choice alongside original Top-K and submit button
    ap = 'webui/app/templates/drafts/a/page.html'
    put(ap, '      <div class="form__run">',
        '      <div class="form__run">\n        {% if heart_search %}' + scheme_inc + '{% endif %}')
    put(ap, '<li class="chip chip--open">평문 기준 검색 · 암호화 미연결</li>',
        '<li class="chip chip--open">평문 / CKKS 검색 선택 가능 · 로컬 연구용</li>')
    put(ap, '입력값은 이 서버에서 벡터로 바뀐 뒤 검색 서버로 전송됩니다. 암호화는 아직 적용되지 않습니다.',
        '검색 방식을 선택하세요. CKKS는 로컬 Client에서 암호화한 뒤 평가 서버로 암호문만 보냅니다.')
    marker(ap, '{# {} #}')

    # B: preserve original presentation layout, add selector to real Heart form only.
    bp = 'webui/app/templates/drafts/b/page.html'
    put(bp, '        <fieldset class="topk">',
        '        {% if heart_fields %}' + scheme_inc + '{% endif %}\n        <fieldset class="topk">')
    put(bp, '평문 검색 실행\n', '선택 방식으로 검색 실행\n')
    put(bp,
        '13개 의료 속성을 이 서버에서 벡터로 바꾼 뒤 Medical-Search-API에서 평문으로 비교합니다. 암호화 단계는 미연결 상태입니다.',
        '검색 방식을 선택하세요. CKKS는 로컬 Client/Server에서 암호문을 계산하며, 평문 모드는 기존 Medical-Search-API를 이용합니다.')
    marker(bp, '{# {} #}')

    # C: same existing form, visual mode selector above Top-K options.
    cp = 'webui/app/templates/drafts/c/page.html'
    put(cp, '            <div class="count" role="radiogroup"',
        '            {% if heart_search %}' + scheme_inc + '{% endif %}\n            <div class="count" role="radiogroup"')
    put(cp, '현재 검색은 평문 코사인 유사도 기반이며, CKKS 암호화는 아직 적용되지 않았습니다.',
        '검색 방식을 선택할 수 있어요. CKKS 모드에서는 암호화된 Query를 평가 서버로 전송합니다.')
    put(cp, "{{ '평문 검색 연결 · 암호화 미연결' if heart_search else '검색 API 연결 대기' }}", "{{ '평문 / CKKS 검색 선택 가능' if heart_search else '검색 API 연결 대기' }}")
    marker(cp, '{# {} #}')

    # D already has 'method' selector for mock. Keep it in legacy mode; switch to
    # CKKS/Plaintext radio choices in the real 13-field Heart form.
    dp = 'webui/app/templates/drafts/d/page.html'
    put(dp,
        '          <div class="query__group">\n            <fieldset class="fs">\n              <legend class="fs__legend">방식</legend>',
        '          <div class="query__group">\n            {% if heart %}' + scheme_inc + '{% else %}\n            <fieldset class="fs">\n              <legend class="fs__legend">방식</legend>')
    put(dp,
        '            </fieldset>\n\n            <div class="run">',
        '            </fieldset>\n            {% endif %}\n\n            <div class="run">')
    put(dp, '평문 검색 · Medical-Search-API</p>', '검색 방식 선택 가능 · CKKS / 평문</p>')
    put(dp,
        '13개 의료 속성을 이 서버에서 벡터로 바꾼 뒤 검색 API에서 평문 코사인 유사도로 검색합니다. 암호화 단계는 아직 연결되지 않았습니다.',
        '평문 모드는 Medical-Search-API에서, CKKS 모드는 별도 로컬 평가 서버에서 계산합니다. 시간과 통신 지표의 측정 범위가 다릅니다.')
    marker(dp, '{# {} #}')

    # A result contains own stale snapshot, other screens have data-heart-*.
    ar = 'webui/app/templates/drafts/a/_results.html'
    put(ar,
        'data-top-k="{{ result.top_k }}"',
        'data-top-k="{{ result.top_k }}" data-scheme="{{ result.scheme | default(\'plaintext\') }}"')
    marker(ar, '{# {} #}')
    for key, result_path in (('b', '_results.html'), ('c', '_heart_results.html'), ('d', '_results.html')):
        p = f'webui/app/templates/drafts/{key}/{result_path}'
        text = work(p)
        old = 'data-heart-top-k="{{ result.top_k }}"'
        if text.count(old) != 1:
            raise RuntimeError(f'Expected exactly one heart topk marker in {p}; found {text.count(old)}')
        put(p, old, old + ' data-heart-scheme="{{ result.scheme | default(\'plaintext\') }}"')
        marker(p, '{# {} #}')
    # B: accurate labels for CKKS flows and execution time.
    br = 'webui/app/templates/drafts/b/_results.html'
    put(br, "{% if not meta.backend.encrypted %}설계상 {% endif %}",
        "{% if not (result and result.encrypted) and not meta.backend.encrypted %}설계상 {% endif %}")
    put(br, "(전처리 + {{ '서버 계산' if result.timing.server_measured else '요청 왕복' }})",
        "(전처리 + {{ '로컬 CKKS Client 실행' if result.encrypted else ('서버 계산' if result.timing.server_measured else '요청 왕복') }})")
    put(br, "{{ result.timing.round_trip_text }}</b> (전송 포함)",
        "{{ result.timing.round_trip_text }}</b> ({{ 'Go Client 전체 실행, 서버 단독 시간 아님' if result.encrypted else '전송 포함' }})")

    # C: update hard-coded plaintext-only stage explanations after a real CKKS run.
    cr = 'webui/app/templates/drafts/c/_heart_results.html'
    put(cr,
        '입력값은 클라이언트에서 벡터화하고, 서버에서 평문 코사인 유사도를 계산했어요.',
        "{{ '클라이언트에서 벡터를 암호화하고, 서버에서 HE-Cossim을 수행한 뒤 클라이언트가 복호화했어요.' if result.encrypted else '입력값은 클라이언트에서 벡터화하고, 서버에서 평문 코사인 유사도를 계산했어요.' }}")
    put(cr, '<p class="panel__aside">암호화 검색은 아직 연결 전</p>',
        '<p class="panel__aside">{{ "CKKS 암호화 검색 완료" if result.encrypted else "암호화 검색은 아직 연결 전" }}</p>')
    put(cr, '등록 기록 {{ result.searched }}건과 평문으로 비교했어요',
        '등록 기록 {{ result.searched }}건을 {{ "암호문" if result.encrypted else "평문" }}으로 비교했어요')
    put(cr, '<span class="tech__text">Medical-Search-API · Cosine Similarity</span>',
        '<span class="tech__text">{{ "CKKS Server · HE-Cossim" if result.encrypted else "Medical-Search-API · Cosine Similarity" }}</span>')
    put(cr, '<li class="stage stage--not_connected">',
        '<li class="stage stage--{{ \'done\' if result.encrypted else \'not_connected\' }}">')
    put(cr, '<span class="heart-node heart-node--off" aria-hidden="true">○</span>',
        '<span class="heart-node heart-node--{{ \'done\' if result.encrypted else \'off\' }}" aria-hidden="true">{{ "✓" if result.encrypted else "○" }}</span>')
    put(cr, 'CKKS / Blind-Match 암호화 검색은 아직 연결 전이에요',
        '{{ "CKKS 점수를 클라이언트에서 복호화하고 Top-K를 골랐어요" if result.encrypted else "CKKS / Blind-Match 암호화 검색은 아직 연결 전이에요" }}')
    put(cr, '<span class="tag tag--not_connected">미연결</span>',
        '<span class="tag tag--{{ \'done\' if result.encrypted else \'not_connected\' }}">{{ "완료" if result.encrypted else "미연결" }}</span>')
    put(cr, '<span class="tech__text">향후 BlindMatchCore 연동 예정</span>',
        '<span class="tech__text">{{ "BlindMatchCore · Go CKKS Client/Server" if result.encrypted else "향후 BlindMatchCore 연동 예정" }}</span>')
    put(cr, '지금은 연구용 공개 데이터의 평문 검색 결과이며 실제 의료 진단에 사용하지 않습니다.',
        '지금은 연구용 공개 데이터의 {{ "CKKS 암호화" if result.encrypted else "평문" }} 검색 결과이며 실제 의료 진단에 사용하지 않습니다.')

    # D: distinguish CKKS elapsed CLI wall time from measured server-only latency.
    dr = 'webui/app/templates/drafts/d/_results.html'
    put(dr, "전처리(이 서버)와 매칭({{ '검색 API가 보고한 계산 시간' if result.timing.server_measured else '요청 왕복, 전송 포함' }})의 합",
        "전처리와 {{ '로컬 CKKS Client 전체 실행 시간' if result.encrypted else ('검색 API가 보고한 계산 시간' if result.timing.server_measured else '요청 왕복, 전송 포함') }}의 합")
    put(dr, ' · 요청 왕복 {{ result.timing.round_trip_text }}(전송 포함)',
        ' · {{ "Go Client 실행" if result.encrypted else "요청 왕복" }} {{ result.timing.round_trip_text }}({{ "서버 단독 계산 시간이 아님" if result.encrypted else "전송 포함" }})')
    put(dr, '<li><b>통신량</b> 검색 API와 주고받은 HTTP 본문 크기 · 헤더 제외</li>',
        '<li><b>통신량</b> 평문 API는 HTTP 본문 크기(헤더 제외). CKKS 모드에서는 아직 통신량 미측정(—)</li>')

    # Mode changes should flag current results as stale too.
    aj = 'webui/app/static/drafts/a/extra.js'
    put(aj, '      topK: sheet.dataset.topK\n',
        '      topK: sheet.dataset.topK,\n      scheme: sheet.dataset.scheme || "plaintext"\n')
    put(aj, '      searched.topK !== form.elements.top_k.value ||\n',
        '      searched.topK !== form.elements.top_k.value ||\n      searched.scheme !== (form.elements.scheme && form.elements.scheme.value || "plaintext") ||\n')
    put(aj, "  form.addEventListener('input', showStaleNotice);", "  form.addEventListener('input', showStaleNotice);\n  form.addEventListener('change', showStaleNotice);")
    marker(aj, '/* {} */')

    cj = 'webui/app/static/drafts/c/heart.js'
    put(cj, "    var stale = current.get('top_k') !== snapshot.dataset.heartTopK ||",
        "    var stale = current.get('scheme') !== (snapshot.dataset.heartScheme || 'plaintext') ||\n      current.get('top_k') !== snapshot.dataset.heartTopK ||")
    marker(cj, '/* {} */')

    hj = 'webui/app/static/shared/heart-stale.js'
    put(hj, "    var stale = String(current.get('top_k')) !== snapshot.getAttribute('data-heart-top-k') ||",
        "    var stale = String(current.get('scheme')) !== (snapshot.getAttribute('data-heart-scheme') || 'plaintext') ||\n      String(current.get('top_k')) !== snapshot.getAttribute('data-heart-top-k') ||")
    marker(hj, '/* {} */')

    # Only after all patches passed, write backups and updated files.
    backup_dir = ROOT / '.ckks-ui-backup' / dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    backup_dir.mkdir(parents=True, exist_ok=False)
    for path in changes:
        target = backup_dir / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    ignore = ROOT / '.gitignore'
    before_ignore = ignore.read_text(encoding='utf-8') if ignore.exists() else ''
    if '/.ckks-ui-backup/' not in before_ignore:
        ignore.write_text(before_ignore.rstrip() + '\n/.ckks-ui-backup/\n', encoding='utf-8')
    for path, content in changes.items():
        path.write_text(content, encoding='utf-8')
    print(f'Integrated CKKS mode in existing A/B/C/D UI. Modified {len(changes)} existing files.')
    print('Backups:', backup_dir)
    print('Main UI: http://127.0.0.1:8123/ and /drafts/b, /drafts/c, /drafts/d')
    print('No plaintext fallback for failed CKKS searches.')


if __name__ == '__main__':
    try:
        install()
    except Exception as exc:
        sys.exit(f'ERROR: {exc}. No existing files were modified before successful validation.')
