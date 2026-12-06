# VEIL — Diabetes 전체 101,746건 CKKS 검색을 C/D UI에 연결

## 구성

- **BlindMatchCore** `cmd/diabetes-network`: 기존 `-query-index` 유지 + 새 `-query-file <64D CSV>` 옵션. UI에서 입력한 64D Query를 실제로 암호화/평가합니다.
- **Interface-** `webui/app/ckks_bridge.py`: `VEIL_CKKS_DIABETES_MODE=full` 선택 시 `diabetes-network` 실행 → 전체 101,746건/13그룹 결과만 검증해 표시. 오류 시 **평문 자동 대체 없음**.
- 기존 **Heart CKKS**, Diabetes **sample** CKKS, 평문 검색은 유지합니다.
- 웹 UI가 사용하는 Go CLI는 질의당 등록·암호화·평가·복호화 과정을 수행합니다. 한 번 검색에 수십 초 걸릴 수 있습니다. 첫 테스트는 다른 요청 없이 단독 실행하세요.

## 1. 작업 준비

전제: `~/CyperCare/BlindMatchCore`에는 이미 `feat/diabetes-network-full` 패치가 적용되어 있고 `go test`를 실행해 보았으며, `~/CyperCare/Interface-`에는 `feat/diabetes-ckks-web-sample`의 코드가 있습니다.

```bash
cd ~/CyperCare/Interface-
git status --short
git branch --show-current
git switch -c feat/diabetes-ckks-full-ui
```

> 기존 feature branch에 미커밋 수정이 있거나 새 브랜치 이름이 이미 존재하면 여기서 중단하고 상태를 확인하세요. `git reset --hard`는 사용하지 않습니다.

압축을 `~/Downloads`에 푼 다음:

```bash
python3 ~/Downloads/VEIL_Full_CKKS_UI/apply.py
```

스크립트는 **두 저장소의 기존 파일 해시를 확인한 뒤**, 백업을 `~/CyperCare/veil-full-ckks-backup-*`에 저장하고 수정합니다. 예상하지 못한 버전이거나 신규 파일이 이미 존재하면 중단합니다. **Git commit/push는 자동으로 하지 않습니다.**

## 2. 테스트 · 빌드

```bash
cd ~/CyperCare/BlindMatchCore
go test -mod=mod ./internal/ckksnet ./cmd/diabetes-network
go build -mod=mod -o ckks-server ./cmd/ckks-server
go build -mod=mod -o diabetes-network ./cmd/diabetes-network
```

```bash
cd ~/CyperCare/Interface-
.venv/bin/python -m unittest discover -s webui/tests -p 'test_diabetes_full_ckks_bridge.py' -v
.venv/bin/python -m unittest discover -s webui/tests -p 'test_diabetes_ckks_bridge.py' -v
.venv/bin/python webui/tests/smoke.py
```

기존 `diabetes-network -query-index 0`도 유효합니다. 웹 UI만 `-query-file`을 사용합니다.

## 3. 서버 실행 (각각 다른 터미널)

**터미널 1 — CKKS 서버 8300**

```bash
cd ~/CyperCare/BlindMatchCore
./ckks-server
```

**터미널 2 — Medical-Search-API 8200** (평문 Heart/Diabetes 검색용)

```bash
cd ~/CyperCare/Medical-Search-API
export VEIL_DATA_DIR="$HOME/CyperCare/preprocessing/data/processed/heart"
export VEIL_EXTRA_DATA_DIRS="$HOME/CyperCare/preprocessing/data/processed/diabetes"
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8200
```

**터미널 3 — 기존 Heart CKKS 세션 복구** (8300을 새로 켰으므로 필요)

```bash
cd ~/CyperCare/BlindMatchCore
./ckks-client setup -dim 32 -data-dir data/heart -state-dir data/client/heart
```

Diabetes **전체 검색 모드**는 별도의 `ckks-client setup`을 하지 않습니다. `diabetes-network`가 **요청할 때마다 13개 그룹을 차례로 등록·검색·해제**합니다. 기존 8,192건 샘플 세션은 전체 검색에 필요 없습니다.

**터미널 4 — Interface 8123**

```bash
cd ~/CyperCare/Interface-
export VEIL_SEARCH_API_URL="http://127.0.0.1:8200"
export VEIL_PIPELINE_DIR="$HOME/CyperCare/preprocessing/data/processed/heart"
export VEIL_DIABETES_PIPELINE_DIR="$HOME/CyperCare/preprocessing/data/processed/diabetes"
export VEIL_CKKS_CORE_DIR="$HOME/CyperCare/BlindMatchCore"
export VEIL_CKKS_HEART_STATE_DIR="$HOME/CyperCare/BlindMatchCore/data/client/heart"
export VEIL_CKKS_DIABETES_MODE="full"
.venv/bin/python -m uvicorn app.main:app --app-dir webui --host 127.0.0.1 --port 8123
```

- C: http://127.0.0.1:8123/drafts/c?dataset=diabetes
- D: http://127.0.0.1:8123/drafts/d?dataset=diabetes
- **CKKS 암호화** 선택 → 임의의 15개 Diabetes 입력값으로 검색 → 101,746건/Top-5 표시.
- Heart 32D CKKS도 별도로 검증해 주세요.
- **평문 / CKKS 결과 비교**: 동일한 101,746건을 대상으로 할 수 있지만, UI에서 직접 입력한 값은 이전 CLI `query 0`과 다를 수 있으므로 Top-5가 같다는 기대는 잘못입니다. 같은 입력으로 두 방식을 실행해 확인하세요.

## 4. 실패 시

- CKKS 검색에서 HTTP 502: CKKS 서버가 정상 실행 중인지, UI 터미널의 `VEIL_CKKS_DIABETES_MODE`가 `full`인지, `diabetes-network`가 빌드됐는지 확인하세요.
- 검색 중 8300 서버를 종료하면 암호화 검색은 실패하고 평문으로 자동 전환하지 않습니다.
- `readiness("diabetes")`는 파일 준비만 확인합니다. 실제 검색 여부는 브라우저/CLI로 검증해야 합니다.
- 샘플 모드로 돌아가기: Interface 서버를 재시작하며 `export VEIL_CKKS_DIABETES_MODE=sample`, 샘플 `ckks-client setup` 필요.

## 5. Commit / Push (테스트 통과 후에만)

**Core 저장소**

```bash
cd ~/CyperCare/BlindMatchCore
git diff --check
git status --short
git add DIABETES_NETWORK_GUIDE.md cmd/ckks-server/main.go cmd/diabetes-network/main.go cmd/diabetes-network/main_test.go internal/ckksnet/protocol.go
git diff --cached --check
git diff --cached --stat
git commit -m "feat: support full Diabetes CKKS network search with custom queries"
git push -u origin feat/diabetes-network-full
```

**Interface 저장소**

```bash
cd ~/CyperCare/Interface-
git diff --check
git status --short
git add webui/app/ckks_bridge.py webui/app/templates/drafts/c/page.html webui/app/templates/drafts/c/_heart_results.html webui/app/templates/drafts/d/page.html webui/tests/test_diabetes_full_ckks_bridge.py DIABETES_FULL_UI_GUIDE.md
git diff --cached --check
git diff --cached --stat
git commit -m "feat: connect full Diabetes CKKS search to C and D UI"
git push -u origin feat/diabetes-ckks-full-ui
```

**중요:** 데이터 CSV, `data/`, `secret.key`, `session.json`, 결과 JSON은 커밋·Push하지 마세요. `go build`로 만든 실행 파일도 절대 포함하지 마세요.

## 한계

- 이 작업은 localhost 연구용 데모입니다. TLS/인증/레이트 리밋이 없고, 동시 다중 요청에 대비한 워커 큐가 없습니다. 외부 공개 서버나 실제 환자 데이터에 사용하지 마세요.
- 서버에는 비밀키를 보내지 않습니다. CKKS 정확도 검증 수치는 사용자가 수행한 Query 0의 전체 DB 실험에 해당하며, **임의의 웹 UI 입력**에서 동일한 정확도는 아직 측정 전입니다.
