# CyperCare 기존 웹 UI에 CKKS 검색 통합 (2026-12-03)

## 적용 범위

기존 `Interface-` A·B·C·D 화면을 유지하면서 각 화면에 `Plaintext / CKKS 암호화` 선택 기능을 추가합니다.
- A: 메인 의료진 검색 화면 (`/`)
- B: 암호화 파이프라인 화면 (`/drafts/b`)
- C: 단계형 검색 (`/drafts/c`)
- D: 벤치마크 콘솔 (`/drafts/d`)

기존 `Medical-Search-API` 평문 검색은 보존됩니다. CKKS 모드에서 검색 오류가 발생해도 **평문 검색으로 자동 전환하지 않습니다**.

현재 CKKS 경로는 `Interface-`의 신뢰된 로컬 Python 백엔드가 `BlindMatchCore/ckks-client` Go 실행 파일을 호출하고, Go 클라이언트가 `127.0.0.1:8300`의 `ckks-server`로 암호문을 전송하는 구조입니다. **브라우저 내 CKKS 암호화는 아닙니다.**

## 설치 (macOS / zsh)

1. 기존 `/ckks` 데모가 정상 동작한 상태에서 작업합니다. (같은 브릿지 사용)
2. 다운로드한 `CyperCare_Integrated_CKKS_UI.zip` 파일을 `~/Downloads/`에 둡니다.
3. Interface 폴더에서 실행합니다.

```bash
cd ~/CyperCare/Interface-

# 이미 존재하는 /ckks bridge 파일과 사용자 수정 파일은 덮어쓰지 않음
unzip -n ~/Downloads/CyperCare_Integrated_CKKS_UI.zip -d .

# 기존 UI 코드를 백업 후 연결
python3 tools/integrate_ckks_ui.py

# 문법 확인
.venv/bin/python -m py_compile \
  webui/app/main.py \
  webui/app/heart_query.py \
  webui/app/ckks_bridge.py
```

현재 Interface- 소스와 설치 프로그램이 기대한 구조가 다르면 **기존 코드 수정 전에 중단**하고 어떤 패턴이 다른지 오류를 알려 줍니다. 이 경우 오류 메시지를 확인하고 최신 코드를 합치는 작업이 필요합니다.

기존 파일의 백업은 `Interface-/.ckks-ui-backup/` 에 보관하고, `.gitignore`에 자동 추가합니다.

## 실행

터미널 1 (CKKS 서버):

```bash
cd ~/CyperCare/BlindMatchCore
./ckks-server
```

새로 서버를 켰다면 터미널 2에서 Heart DB를 다시 등록합니다.

```bash
cd ~/CyperCare/BlindMatchCore
./ckks-client setup -dim 32 -data-dir data/heart -state-dir data/client/heart
```

터미널 3 (UI):

```bash
cd ~/CyperCare/Interface-
export VEIL_PIPELINE_DIR="$HOME/CyperCare/preprocessing/data/processed/heart"
# 기존 평문 검색 API도 켠 경우에만 사용 (선택)
# export VEIL_SEARCH_API_URL="http://127.0.0.1:8200"
.venv/bin/python -m uvicorn app.main:app --app-dir webui --host 127.0.0.1 --port 8123
```

브라우저에서 `http://127.0.0.1:8123/` 를 엽니다. 기존 13개 의료 특징 폼 아래의 **검색 방식**에서 **CKKS 암호화**를 선택하고 검색을 실행하면 원래 결과 UI에서 Top-K 점수를 볼 수 있습니다. B·D는 CKKS 단계 실행 여부를 표시하고 **총 로컬 Go Client 실행 시간**을 기록합니다. 이는 **HE 서버 단독 계산 시간이나 HTTP 본문 통신량이 아닙니다**.

평문 API 없이 CKKS 서버만 준비된 경우에는 기본 검색 방식이 CKKS로 선택됩니다. 둘 다 준비된 경우에는 기존 기능 보존을 위해 평문이 기본입니다. 선택한 CKKS가 실패하면 오류가 표시됩니다.

## 확인 방법

- A: `http://127.0.0.1:8123/` 에서 CKKS 검색 Top-K 기록 확인
- B: `http://127.0.0.1:8123/drafts/b` 에서 암호화 단계 `완료` 확인
- C: `http://127.0.0.1:8123/drafts/c` 에서 평문 전용 안내가 CKKS 완료 설명으로 바뀌는지 확인
- D: `http://127.0.0.1:8123/drafts/d` 에서 CKKS 검색 및 시간(로컬 CLI 전체 실행, 서버 단독 연산 아님) 확인
- CKKS 서버를 임시로 종료한 뒤 CKKS 검색을 누르면 오류가 떠야 하며 **평문 검색으로 대체되면 안 됩니다**

`/ckks`의 기존 독립 검증용 페이지도 계속 남습니다.

## Git 업로드

먼저 변경사항을 확인하고 `.ckks-ui-backup/`, `*.before_ckks`, 실제 의료데이터 및 비밀키가 추적되지 않는지 확인하세요.

```bash
cd ~/CyperCare/Interface-
git status --short

git add .gitignore \
  webui/app/main.py webui/app/heart_query.py \
  webui/app/ckks_bridge.py webui/app/ckks_routes.py \
  webui/app/templates/ckks/page.html \
  webui/app/templates/shared/_ckks_scheme.html \
  webui/app/static/shared/ckks-mode.css \
  webui/app/templates/drafts/a/page.html webui/app/templates/drafts/a/_results.html \
  webui/app/templates/drafts/b/page.html webui/app/templates/drafts/b/_results.html \
  webui/app/templates/drafts/c/page.html webui/app/templates/drafts/c/_heart_results.html \
  webui/app/templates/drafts/d/page.html webui/app/templates/drafts/d/_results.html \
  webui/app/static/drafts/a/extra.js webui/app/static/drafts/c/heart.js \
  webui/app/static/shared/heart-stale.js \
  tools/integrate_ckks_ui.py tools/install_ckks_ui.py \
  INTEGRATED_CKKS_UI_GUIDE.md

git diff --cached --name-only
git diff --cached --check
# 확인 후:
git commit -m "feat: integrate local CKKS search into existing medical UI"
git push -u origin "$(git branch --show-current)"
```

## 제한사항

- CKKS 검색은 Heart 32D/283건 세션 기준입니다. Diabetes 64D의 웹 폼은 아직 아닙니다.
- 선택 모드에 따라 평문 API와 CKKS Session이 서로 다른 DB를 대상으로 할 수 있으므로 **동일 DB인지 확인하기 전에는 수치 비교를 정확도 실험으로 해석하지 마세요**.
- CKKS 서버는 세션을 **메모리에만 보관**하므로 재시작하면 `setup`이 필요합니다.
- 서버 인증·TLS·실제 의료정보 접근통제는 아직 없습니다. `127.0.0.1` 연구 환경에서만 사용하세요.
- **절대** `secret.key` 또는 비밀 전처리기/의료 데이터 벡터를 GitHub에 올리지 마세요.
