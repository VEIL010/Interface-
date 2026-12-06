# Diabetes 64D CKKS 웹 검색 연결

Heart 검색과 기존 평문 Diabetes 101,746건 검색은 유지하면서 **Diabetes 1,004건 CKKS 샘플 검색**을 C/D 화면에서 고를 수 있도록 연결합니다. `ckks-hec3` 선택 시 **로컬 Go Client → CKKS 평가 서버(8300) → 로컬 Go Client**로 실행합니다. 암호화 실패 시 평문으로 자동 대체하지 않습니다.

> 이 패키지는 `Interface-`의 `main`(2026-12-04 기준)에 적용하도록 작성됐습니다. **아직 실기기에서 Go 암호화 검색을 돌린 결과가 아니므로 아래 순서대로 확인해야 합니다.** 연결되는 암호화 데이터셋은 1,004건 샘플입니다. 기존 101,746건 **전체** Diabetes CKKS Client/Server는 이 작업 범위가 아닙니다.

## 1. Interface 코드 반영

압축을 `~/Downloads/VEIL_Diabetes_CKKS_UI/`에 푼 다음:

```bash
cd ~/CyperCare/Interface-
git switch main
git pull --ff-only origin main
python3 ~/Downloads/VEIL_Diabetes_CKKS_UI/apply_diabetes_ckks_ui.py
.venv/bin/python -m pip install -r webui/requirements-dev.txt
.venv/bin/python -m pytest -q webui/tests/test_diabetes_ckks_bridge.py
.venv/bin/python webui/tests/smoke.py
```

스크립트는 `feat/diabetes-ckks-web-sample` 새 브랜치에서 기존 파일을 변경합니다. 작업 트리가 깨끗하지 않으면 중단하며, 원본 파일은 `~/CyperCare/diabetes-ckks-ui-backup-.../`에 별도로 백업합니다. 새로운 파일을 강제로 덮어쓰지 않습니다.

## 2. 전체 전처리 데이터에서 같은 기준의 1,004건 샘플 추출

**중요:** `preprocess.py --sample-size 1024`로 새로 학습한 결과는 사용하면 안 됩니다. UI는 **전체 Diabetes DB로 학습한 `preprocessor.joblib`**을 사용하므로, CKKS 샘플도 해당 전처리기로 이미 변환한 `data/processed/diabetes/database_vectors.csv`의 앞 1,004건을 써야 합니다. 이번 추출 스크립트가 그 일을 합니다.

```bash
cd ~/CyperCare/Interface-
~/CyperCare/preprocessing/.venv/bin/python tools/prepare_diabetes_ckks_ui.py
```

출력은 `~/CyperCare/BlindMatchCore/data/diabetes/ui-sample-64/`의 `database.csv`, `ids.txt`, `query.csv`, `ui_manifest.json`입니다. 모두 전처리 데이터에서 파생된 **평문**이므로 Git에 올리지 마세요.

이미 샘플 출력 폴더가 있으면 스크립트가 덮어쓰지 않고 중단합니다. 새 전처리 결과로 다시 만들 때만 `--force`를 붙인 뒤 **반드시 CKKS setup도 다시 실행**하세요.

## 3. Go CKKS Client/Server 빌드

```bash
cd ~/CyperCare/BlindMatchCore
git switch feat/blind-match-32d
go build -mod=mod -o ckks-server ./cmd/ckks-server
go build -mod=mod -o ckks-client ./cmd/ckks-client
go test -mod=mod ./internal/ckksnet
```

터미널 1:

```bash
cd ~/CyperCare/BlindMatchCore
./ckks-server
```

터미널 2 (서버가 실행 중일 때):

```bash
cd ~/CyperCare/BlindMatchCore
./ckks-client setup -dim 64 -data-dir data/diabetes/ui-sample-64 -state-dir data/client/diabetes-ui-sample64
./ckks-client search -state-dir data/client/diabetes-ui-sample64 -query-file data/diabetes/ui-sample-64/query.csv -topk 5 -verify-data-dir data/diabetes/ui-sample-64
```

첫 번째 `setup`에서 암호화된 DB 1,004건이 서버에 등록됩니다. Client에서 개인키를 보관합니다. 서버 재시작 시 `setup`을 다시 실행해야 합니다. 이 명령이 실패하면 UI 연결보다 먼저 Go Client/Server 실행 오류를 해결해야 합니다.

## 4. 웹 UI 실행 및 확인

기존 Medical-Search-API 서버(8200)를 Heart/Diabetes 평문용으로 그대로 사용합니다. Interface 서버를 실행할 때:

```bash
cd ~/CyperCare/Interface-
export VEIL_SEARCH_API_URL="http://127.0.0.1:8200"
export VEIL_PIPELINE_DIR="$HOME/CyperCare/preprocessing/data/processed/heart"
export VEIL_DIABETES_PIPELINE_DIR="$HOME/CyperCare/preprocessing/data/processed/diabetes"
.venv/bin/python -m uvicorn app.main:app --app-dir webui --host 127.0.0.1 --port 8123
```

- C UI: http://127.0.0.1:8123/drafts/c?dataset=diabetes
- D UI: http://127.0.0.1:8123/drafts/d?dataset=diabetes
- `검색 방식`에서 **CKKS 암호화**를 선택하고 검색합니다.

정상이라면 샘플 **1,004건**의 Top-5를 출력합니다. 반면 평문을 선택하면 전체 **101,746건**에서 검색하므로 Top-5가 달라도 직접적인 정확도 비교는 아닙니다. 같은 샘플을 기준으로 비교할 때는 CLI의 `-verify-data-dir`를 사용하거나 별도의 동일-DB 평문 테스트를 수행하세요.

**검증 포인트:** `CKKS Client/Server`, `1,004건`, `Dxxxxx` 결과 ID가 표시되어야 합니다. **CKKS 서버를 종료했을 때는 오류만 표시되고 평문 결과로 대체되지 않아야 합니다.**

## 5. GitHub 업로드

```bash
cd ~/CyperCare/Interface-
git status --short
git add webui/app/ckks_bridge.py webui/app/heart_query.py webui/app/modes.py webui/app/templates/drafts/c/page.html webui/app/templates/drafts/c/_heart_results.html webui/app/templates/drafts/d/page.html webui/tests/smoke.py webui/tests/test_diabetes_ckks_bridge.py tools/prepare_diabetes_ckks_ui.py DIABETES_CKKS_UI_GUIDE.md
git commit -m "feat: connect Diabetes 64D CKKS sample search to C and D UI"
git push -u origin feat/diabetes-ckks-web-sample
```

GitHub에서 새 PR을 만들고 팀원 테스트 후 병합하세요. **코드/테스트만 커밋**하고 `data/`, `secret.key`, `session.json`, 환자 벡터는 절대 커밋하지 않습니다.

## 상태와 한계

- Python/HTML UI 코드 + 오프라인 Bridge 테스트 준비: 완료
- 실환경 `ckks-client` 빌드와 실제 1,004건 암호화 검색: Mac에서 확인 필요
- 전체 101,746건 Diabetes CKKS 네트워크 검색: 미구현
- 실제 의료 운영 환경 보호(TLS, 인증, 안전한 키 보관 등): 지원하지 않음
