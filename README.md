# VEIL Interface

VEIL의 의료 기록 유사도 검색 웹 인터페이스입니다. VEIL은 [Blind-Match (CIKM 2024)](https://arxiv.org/abs/2408.06167)의 CKKS 기반 1:N 매칭을 의료 기록 유사도 검색에 적용해 본 연구용 프로토타입입니다. 매칭 알고리즘은 원논문의 것이며, VEIL은 그 재구현과 의료 데이터 적용을 다룹니다.

시안은 C(단계형 가이드)·D(벤치마크 콘솔) 두 개이며, 화면 위의 **데이터셋** 전환으로 두 모드를 따로 운영합니다. CSV 데이터셋을 일괄 등록하고 등록본별 전처리기로 검색하는 화면도 제공합니다. 기본 검색은 공개·합성 연구 데이터에 대한 평문 코사인 유사도 검색이며, 두 모드 모두 검색 방식에서 로컬 CKKS 암호화 검색을 고를 수 있습니다([CKKS 암호화 검색 연결](#ckks-암호화-검색-연결)).

| 저장소 | 역할 |
| --- | --- |
| [Medical-Data-Pipeline](https://github.com/VEIL010/Medical-Data-Pipeline) | 의료 데이터 전처리와 벡터화 |
| [Medical-Search-API](https://github.com/VEIL010/Medical-Search-API) | 평문 검색 API, 벡터 DB 일괄 등록 |
| [BlindMatchCore](https://github.com/VEIL010/BlindMatchCore) | Go + Lattigo v5 CKKS 암호화 검색 |
| **Interface-** (여기) | 의료 속성 입력, 검색 방식 선택, 결과 표시 |

| 모드 | 입력 속성 | 벡터 | 전처리기 (Medical-Data-Pipeline 산출물) | 검색 API DB |
| --- | --- | --- | --- | --- |
| 심장질환 `?dataset=heart` | UCI Heart Disease 13개 | 32D | `VEIL_PIPELINE_DIR` (`data/processed/heart`) | 기본 DB (`VEIL_DATA_DIR`) |
| 당뇨 `?dataset=diabetes` | UCI Diabetes 130-US Hospitals 15개 | 64D | `VEIL_DIABETES_PIPELINE_DIR` (`data/processed/diabetes`) | `diabetes` (`VEIL_EXTRA_DATA_DIRS`) |

질의 폼은 숨은 `dataset` 값을 함께 보내고, Interface 는 그 모드의 전처리기로 벡터를 만든 뒤 검색 API 에 `{"dataset": "<모드>"}` 로 DB 를 지정해 검색합니다. 팀 파이프라인(`preprocess.py`)은 수정하지 않고 산출물 폴더만 읽습니다.

## 화면과 테스트 경로

로컬 서버를 실행한 뒤 다음 화면을 열 수 있습니다. `/` 는 C 로 이동합니다.

| 화면 | 테스트할 기능 |
| --- | --- |
| [C · 심장질환](http://127.0.0.1:8123/drafts/c?dataset=heart) · [C · 당뇨](http://127.0.0.1:8123/drafts/c?dataset=diabetes) | 입력, 검색 과정, 유사 기록을 단계별로 확인 |
| [C · 합성 데이터 데모](http://127.0.0.1:8123/drafts/c?state=legacy) | 합성 데이터 Top-3 검색과 상세 기록 열람 허용·거부 시연 |
| [D · 심장질환](http://127.0.0.1:8123/drafts/d?dataset=heart) · [D · 당뇨](http://127.0.0.1:8123/drafts/d?dataset=diabetes) | 실제 검색의 단계별 시간(전처리·검색 API 계산·요청 왕복)과 통신량을 측정 |
| [D · 합성 데이터 데모](http://127.0.0.1:8123/drafts/d?state=legacy) | 합성 데이터 검색과 단계별 실행 시간 확인 |
| [DB · 데이터셋 등록](http://127.0.0.1:8123/datasets/register) | CSV 전체 행 검증·인코딩 후 Medical-Search-API에 평문 등록 |
| [DB · 등록본 검색](http://127.0.0.1:8123/datasets/) | 일괄 등록한 데이터셋에서 유사 기록 Top-K 검색 |

[전체 시안 목록](http://127.0.0.1:8123/drafts)은 `/drafts` 주소로 엽니다. 합성 데이터 데모의 JSON API 문서는 [`/api/docs`](http://127.0.0.1:8123/api/docs), 상태 확인은 `/healthz`에 있습니다. Heart 전용 CKKS 독립 검증 화면 `/ckks`도 남아 있습니다.

DB 등록·등록본 검색은 같은 Interface 서버의 `/datasets/register`, `/datasets/`에 포함됩니다. 화면 상단 메뉴의 **DB 등록**, **등록 DB 검색**으로 이동합니다. 실제 등록에는 아래 [DB 일괄 등록 연결](#db-일괄-등록-연결) 설정이 필요합니다.

## 검색 API 연결

검색 API 연결은 선택 사항입니다. 연결 설정이 비어 있거나 그 모드의 전처리기가 없으면 C·D는 합성 데이터 데모로 열립니다.

1. [Medical-Data-Pipeline README](https://github.com/VEIL010/Medical-Data-Pipeline#readme)의 실행 방법을 따라 `python preprocess.py --dataset heart` 와 `python preprocess.py --dataset diabetes` 를 실행합니다. 전체 데이터 기준 등록 DB는 Heart 283건(32D), Diabetes 101,746건이며, 당뇨 모드는 64D를 기준으로 하므로 산출물 `metadata.json`의 `padded_dimension`이 64인지 확인합니다.
2. [Medical-Search-API 실행 방법](https://github.com/VEIL010/Medical-Search-API#실행)을 따라 별도 터미널에서 API를 포트 `8200`으로 실행합니다. `VEIL_DATA_DIR`은 heart 산출물, `VEIL_EXTRA_DATA_DIRS`는 diabetes 산출물 폴더로 지정합니다 (각 폴더 `metadata.json`의 `dataset` 값이 DB 이름이 됩니다).
3. `Interface-` 루트에서 아래 환경 변수를 설정한 뒤, 같은 PowerShell에서 [로컬 실행](#로컬-실행) 명령을 실행합니다. 예시는 저장소들이 같은 상위 폴더에 있을 때의 경로입니다.

```powershell
$env:VEIL_SEARCH_API_URL = "http://127.0.0.1:8200"
$env:VEIL_PIPELINE_DIR = (Resolve-Path "..\Medical-Data-Pipeline\data\processed\heart").Path
$env:VEIL_DIABETES_PIPELINE_DIR = (Resolve-Path "..\Medical-Data-Pipeline\data\processed\diabetes").Path
```

| 환경 변수 | 설명 |
| --- | --- |
| `VEIL_SEARCH_API_URL` | Medical-Search-API 주소. 없으면 검색을 켜지 않습니다 |
| `VEIL_SEARCH_API_KEY` | 검색 서버에 `VEIL_API_KEY`를 설정한 경우 같은 값을 사용합니다 |
| `VEIL_PIPELINE_DIR` | 심장질환 모드의 `preprocessor.joblib`·`metadata.json` 폴더. 기본값은 `webui/.pipeline-data`입니다 |
| `VEIL_DIABETES_PIPELINE_DIR` | 당뇨 모드의 산출물 폴더. 기본값은 `webui/.pipeline-data-diabetes`입니다 |

전처리기를 만들 때는 `webui/requirements.txt`와 같은 scikit-learn 버전을 사용하고, 팀에서 생성한 `preprocessor.joblib`을 사용합니다.

## CKKS 암호화 검색 연결

CKKS 검색도 선택 사항입니다. C·D의 **검색 방식**에서 **CKKS 암호화**를 고르면 Interface 서버가 [BlindMatchCore](https://github.com/VEIL010/BlindMatchCore)의 Go 실행 파일을 로컬에서 실행하고, Go Client가 `127.0.0.1:8300`의 `ckks-server`와 통신합니다. 이 경로는 Medical-Search-API(8200)를 거치지 않습니다. 브라우저 안에서 암호화하는 구조는 아닙니다. 브라우저는 의료 속성을 로컬 Interface 서버에 평문으로 보내고, 비밀키는 로컬 Go Client만 가지며, 평가 서버에는 암호문만 전달됩니다. CKKS 검색이 실패하면 오류를 표시하고 평문 검색으로 자동 대체하지 않습니다.

| 모드 | 검색 대상 | 필요한 것 |
| --- | --- | --- |
| 심장질환 | Heart 32D CKKS 세션 (전체 283건) | `ckks-client` 실행 파일, 세션 폴더의 `session.json`·`secret.key` |
| 당뇨 `sample` (기본) | 전체 전처리 결과에서 뽑은 64D 샘플 (기본 1,004건, 최대 8,192건) | 위와 같음 + `tools/prepare_diabetes_ckks_ui.py`로 만든 샘플 |
| 당뇨 `full` | 전체 64D DB (101,746건) | `diabetes-network` 실행 파일, 산출물 폴더의 `database_vectors.csv`·`database_ids.csv` |

1. BlindMatchCore에서 `ckks-server`, `ckks-client`, `diabetes-network`를 저장소 루트에 빌드합니다(예: `go build -mod=mod -o ckks-server ./cmd/ckks-server`). Windows에서는 `ckks-client.exe`, `diabetes-network.exe` 이름으로 찾습니다. 2026-12-13 확인 기준으로 이 `cmd/`들은 BlindMatchCore `main`이 아니라 `feat/diabetes-network-full` 브랜치에 있습니다. 빌드와 데이터 준비는 BlindMatchCore 문서를 따릅니다.
2. 별도 터미널에서 `ckks-server`를 실행합니다. 서버는 세션을 메모리에만 두므로 재시작하면 `setup`을 다시 해야 합니다.
3. Heart 세션을 등록합니다: `ckks-client setup -dim 32 -data-dir data/heart -state-dir data/client/heart`.
4. 당뇨 `sample` 모드는 샘플을 추출한 뒤 세션을 등록합니다. 추출 스크립트의 기본 경로는 `~/CyperCare/...`이므로 경로를 직접 지정합니다. 샘플은 전체 DB로 학습한 전처리기의 결과에서 뽑아야 하며, 전처리기나 샘플이 바뀌면 추출과 `setup`을 다시 합니다.

```powershell
.\.venv\Scripts\python.exe tools/prepare_diabetes_ckks_ui.py --pipeline-dir "..\Medical-Data-Pipeline\data\processed\diabetes" --core-dir "..\BlindMatchCore"
# BlindMatchCore 폴더에서
.\ckks-client.exe setup -dim 64 -data-dir data/diabetes/ui-sample-64 -state-dir data/client/diabetes-ui-sample64
```

5. 당뇨 `full` 모드는 Interface를 시작하기 전에 `$env:VEIL_CKKS_DIABETES_MODE = "full"`을 설정합니다. 별도 `setup` 없이 검색할 때마다 `diabetes-network`가 전체 DB를 등록·평가하므로 한 번에 오래 걸릴 수 있습니다(제한 시간 300초).

| 환경 변수 | 설명 |
| --- | --- |
| `VEIL_CKKS_CORE_DIR` | BlindMatchCore 폴더. 기본값은 형제 폴더 `BlindMatchCore`입니다 |
| `VEIL_CKKS_HEART_STATE_DIR` | Heart Client 세션 폴더. 기본값은 `<Core>/data/client/heart`입니다 |
| `VEIL_CKKS_DIABETES_MODE` | `sample`(기본) 또는 `full`. 브라우저 요청으로는 바꿀 수 없습니다 |
| `VEIL_CKKS_DIABETES_STATE_DIR` | 당뇨 샘플 세션 폴더. 기본값은 `<Core>/data/client/diabetes-ui-sample64`입니다 |
| `VEIL_CKKS_DIABETES_DATA_DIR` | 당뇨 샘플 데이터 폴더. 기본값은 `<Core>/data/diabetes/ui-sample-64`입니다 |

CKKS 검색에도 그 모드의 전처리기(`VEIL_PIPELINE_DIR`, `VEIL_DIABETES_PIPELINE_DIR`)가 필요합니다. 검색 API 없이 CKKS만 준비되면 기본 검색 방식이 CKKS가 됩니다. D 화면의 CKKS 시간은 로컬 Go Client 전체 실행 시간이며, 평가 서버 단독 계산 시간이나 통신량은 표시하지 않습니다. 당뇨 `sample` 모드의 CKKS와 평문은 검색 대상 건수가 다르므로 두 결과를 정확도 비교로 해석하지 않습니다. 세션 폴더, `secret.key`, 샘플 데이터는 Git에 올리지 않습니다.

## DB 일괄 등록 연결

DB 등록과 등록 DB 검색도 데이터셋 모드별로 나뉩니다. `/datasets/register?dataset=heart|diabetes` 처럼 모드를 고르면 그 모드의 의료 속성(heart 13개 · diabetes 15개)으로 열을 연결하고, 팀 파이프라인의 그 모드 전처리 규칙(`make_preprocessor(dataset)`)으로 학습합니다. 당뇨 CSV는 원본 표기(나이 `[60-70)`, `None`·`>8`·`Steady` 같은 글자 범주)를 그대로 받습니다. 검색 API에는 모드별 활성 등록본이 따로 있어, 한 모드를 등록해도 다른 모드의 등록본은 바뀌지 않습니다. 각 모드에 합성 예시 CSV가 있습니다 (`webui/app/data/dataset-sample.csv`, `dataset-sample-diabetes.csv`).

세 저장소를 같은 상위 폴더에 준비합니다: `Interface-`, `Medical-Data-Pipeline`, `Medical-Search-API`. 인코딩 코드는 Pipeline에서 읽으며 이 저장소에 복제하지 않습니다. SQL 연결·스키마 파일만 등록하는 기능은 아직 없으며, 실제 행이 있는 UTF-8 CSV(1 MiB 이하, 2,000행 이하)를 사용합니다.

1. [Medical-Search-API 실행 안내](https://github.com/VEIL010/Medical-Search-API#실행)에 따라 API를 `127.0.0.1:8200`에서 실행합니다. 등록을 허용하려면 API 쪽에 `VEIL_ENROLLMENT_API_KEY` 또는 `VEIL_API_KEY`를 설정합니다. 기존 데이터 파일이 없어도 등록 키가 설정되면 빈 서버에서 첫 등록을 시작할 수 있습니다.
2. Interface 터미널에서는 아래처럼 같은 키와 API 주소를 설정한 뒤 [로컬 실행](#로컬-실행) 명령으로 시작합니다. 키는 브라우저로 전달하지 않습니다.

```powershell
$env:VEIL_SEARCH_API_URL = "http://127.0.0.1:8200"
$env:VEIL_ENROLLMENT_API_KEY = "<API의 등록 키와 같은 값>"
# API 검색도 인증하는 경우 API의 VEIL_API_KEY와 같은 값을 설정합니다.
$env:VEIL_SEARCH_API_KEY = "<API의 검색 키와 같은 값>"
# Pipeline을 다른 위치에 두었다면 preprocess.py가 있는 폴더를 지정합니다.
$env:VEIL_PIPELINE_SOURCE_DIR = (Resolve-Path "..\Medical-Data-Pipeline").Path
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir webui --host 127.0.0.1 --port 8123
```

3. [DB 등록](http://127.0.0.1:8123/datasets/register)에서 **합성 예시 불러오기 → 전체 행 검증 → 평문 등록 동의 → 평문으로 등록**을 누릅니다. 예시 전체 행(심장질환 24행 · 당뇨 40행)으로 전처리기를 학습하고, 첫 행이 검색되는지 자동으로 확인합니다.
4. [등록 DB 검색](http://127.0.0.1:8123/datasets/)에서 의료 속성과 Top-K를 입력합니다. 이 화면은 활성 등록본의 전처리기만 사용하며, DB가 교체되거나 파일 해시가 다르면 검색을 중단합니다.

| 환경 변수 | 설명 |
| --- | --- |
| `VEIL_SEARCH_API_URL` | DB 등록·검색 API 주소. DB 기능은 기본 `http://127.0.0.1:8200`이며 현재 HTTP 루프백 주소만 허용합니다 |
| `VEIL_ENROLLMENT_API_KEY` | `/v1/datasets` 등록 키. 없으면 `VEIL_API_KEY`를 사용합니다. 둘 다 없으면 등록을 거절합니다 |
| `VEIL_SEARCH_API_KEY` | `/v1/meta`, `/v1/search` 인증 키. 없으면 `VEIL_API_KEY`를 사용합니다. API 검색 인증이 꺼져 있으면 생략합니다 |
| `VEIL_PIPELINE_SOURCE_DIR` | 신뢰할 수 있는 `preprocess.py`가 있는 소스 폴더. 기본값은 형제 폴더 `Medical-Data-Pipeline`입니다. 기존 `VEIL_PIPELINE_DIR`(산출물 경로)과 다릅니다 |
| `VEIL_DATASET_CLIENT_DIR` | 등록본별 전처리기·해시·행 번호 매핑의 기관 내 저장 경로. 기본 `webui/.dataset-client`, Git에서 제외됩니다 |

CSV 원본과 의료 속성은 검색 API에 보내지 않습니다. 등록용 전체 행을 사용하고 평가 질의로 분할하지 않으며, 정답(`target`, `num`)·식별자 열을 특징에 매핑하는 것도 거절합니다. CSV와 검증 행은 기관 서비스의 메모리에만 두고, 전처리기와 등록본 정보만 로컬에 저장합니다. 검증 결과는 30분 또는 서버 재시작 후 다시 만들어야 합니다. 전처리기는 학습 통계가 있는 기관 데이터이므로 외부에서 받은 `.joblib`로 바꾸지 않습니다.

기관 서비스와 검색 API는 각각 **단일 프로세스**로 실행합니다(`--workers` 추가 금지). 여러 사용자의 동시 운영, 사용자별 접근 권한, 실제 의료 데이터 보호, CSV 등록본의 CKKS 등록은 아직 구현 범위에 포함되지 않습니다. 등록본을 다른 컴퓨터에서 검색하려면 해당 기관의 신뢰할 수 있는 전처리기 보관·배포 절차가 먼저 필요합니다.

## 로컬 실행

Python 3.12를 기준으로 확인했습니다. 저장소 루트에서 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r webui/requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir webui --host 127.0.0.1 --port 8123
```

브라우저에서 [의료진 검색 화면](http://127.0.0.1:8123/)을 엽니다. macOS와 Linux에서는 `.venv/bin/python`을 사용합니다.

## 스모크 테스트

스모크 테스트는 임시 전처리기와 모의 검색 API를 사용합니다. 별도 검색 서버 없이 합성 데이터 데모와 C·D × 심장질환·당뇨 모드의 검색 연동 경로를 검증할 수 있습니다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r webui/requirements-dev.txt
.\.venv\Scripts\python.exe webui/tests/smoke.py
```

DB 등록 테스트는 `Medical-Data-Pipeline` 소스와 모의 검색 API를 사용합니다. Pipeline이 형제 폴더에 없으면 `VEIL_PIPELINE_SOURCE_DIR`을 먼저 설정합니다. 실제 검색 서버의 저장·활성화 테스트는 `Medical-Search-API` 저장소에서 실행합니다.

```powershell
.\.venv\Scripts\python.exe webui/tests/test_enrollment.py
.\.venv\Scripts\python.exe webui/tests/test_enrollment_modes.py
```

CKKS 브리지 테스트는 Go 실행 파일과 CKKS 서버 없이 입력·결과 검증 로직만 확인합니다. 실제 암호화 검색은 검증하지 않습니다.

```powershell
.\.venv\Scripts\python.exe webui/tests/test_diabetes_ckks_bridge.py
.\.venv\Scripts\python.exe webui/tests/test_diabetes_full_ckks_bridge.py
```

## 폴더 구조

```text
webui/
├── app/            # FastAPI 서버: main.py(화면·라우트), modes.py(데이터셋 모드), heart_query.py(벡터화·검색 호출),
│                   # enrollment.py(DB 등록), ckks_bridge.py(Go CKKS Client 호출), templates/, static/, data/(합성 예시)
├── scripts/        # 합성 기록 생성 스크립트
├── tests/          # 스모크·등록·CKKS 브리지 테스트
├── requirements.txt
└── requirements-dev.txt
tools/              # CKKS UI 준비 스크립트 (prepare_diabetes_ckks_ui.py 등)
docs/screenshots/   # 화면 캡처
```

## 범위와 한계

- 연구·수업용 프로토타입입니다. 공개 데이터셋(UCI Heart Disease, Diabetes 130-US Hospitals)과 합성 데이터만 다루며, 실제 환자 데이터나 의료 서비스에 사용하지 않습니다.
- 유사도 점수는 기록 간 벡터 유사성입니다. 의료적 진단이나 발병 확률이 아니며, 임상적 유용성을 검증하지 않았습니다.
- 모든 구성 요소는 `127.0.0.1`에서 실행하는 것을 전제로 합니다. TLS, 사용자 인증·권한, 안전한 키 보관은 구현하지 않았습니다.
- 암호화 매칭 기법은 Blind-Match 원논문(Choi et al., CIKM 2024)의 것입니다. 원본 구현의 이용 조건은 [BlindMatchCore](https://github.com/VEIL010/BlindMatchCore) README를 참고하세요.

이 저장소의 코드는 [MIT License](LICENSE)를 따릅니다.
