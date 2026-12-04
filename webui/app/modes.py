"""데이터셋 모드: 심장질환(heart, 13개 속성 · 32D) / 당뇨(diabetes, 15개 속성 · 64D).

두 데이터셋은 입력 속성 · 전처리기 · 등록 DB 가 모두 다르므로 화면에서 모드를 골라 따로 운영한다.
모드마다
    - 입력란(fields)과 묶음(groups)
    - Medical-Data-Pipeline 산출물 폴더 (preprocessor.joblib · metadata.json)
    - Medical-Search-API 에서 고를 DB 이름 (검색 요청의 dataset)
    - CKKS 지원 여부
를 정한다. 입력 열 순서와 이름은 팀 파이프라인(preprocess.py 의 DATASETS)과 같아야 한다.

환경 변수
    VEIL_PIPELINE_DIR             heart 산출물 폴더 (기본 webui/.pipeline-data)
    VEIL_DIABETES_PIPELINE_DIR    diabetes 산출물 폴더 (기본 webui/.pipeline-data-diabetes)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import heart_fields

WEBUI_DIR = Path(__file__).resolve().parents[1]


def _field(key, label, en, example, *, unit="", step="1", options=(), required=True, minimum=None, maximum=None):
    return {
        "key": key, "label": label, "en": en, "example": example, "unit": unit,
        "step": step, "options": options, "required": required, "min": minimum, "max": maximum,
    }


# Diabetes 130-US Hospitals — preprocess.py DATASETS["diabetes"] 의 numeric 9개 + categorical 6개.
# age 는 파이프라인이 10년 구간의 중앙값(예: [60-70) → 65)으로 바꾸는 숫자형이다.
DIABETES_FIELDS = (
    _field("age", "나이", "Age (decade midpoint)", "65", unit="세", minimum=0, maximum=100),
    _field("time_in_hospital", "입원 기간", "Time in hospital", "4", unit="일", minimum=1, maximum=14),
    _field("num_lab_procedures", "검사 횟수", "Lab procedures", "44", unit="회", minimum=0, maximum=200),
    _field("num_procedures", "시술 횟수", "Procedures", "1", unit="회", minimum=0, maximum=10),
    _field("num_medications", "투약 종류", "Medications", "16", unit="종", minimum=0, maximum=100),
    _field("number_outpatient", "지난 1년 외래 방문", "Outpatient visits", "0", unit="회", minimum=0, maximum=100),
    _field("number_emergency", "지난 1년 응급 방문", "Emergency visits", "0", unit="회", minimum=0, maximum=100),
    _field("number_inpatient", "지난 1년 입원", "Inpatient visits", "0", unit="회", minimum=0, maximum=100),
    _field("number_diagnoses", "진단 개수", "Diagnoses", "9", unit="개", minimum=0, maximum=20),
    _field("admission_type_id", "입원 유형", "Admission type", "1", options=(
        ("1", "응급"), ("2", "긴급"), ("3", "예약 입원"), ("4", "신생아"),
        ("5", "정보 없음"), ("6", "기록 없음"), ("7", "외상 센터"), ("8", "분류 안 됨"),
    )),
    _field("max_glu_serum", "최대 혈당 검사", "Max glucose serum", "None", required=False, options=(
        ("None", "검사 안 함"), ("Norm", "정상"), (">200", "200 mg/dL 초과"), (">300", "300 mg/dL 초과"),
    )),
    _field("A1Cresult", "HbA1c 검사", "A1C result", ">8", required=False, options=(
        ("None", "검사 안 함"), ("Norm", "정상"), (">7", "7% 초과"), (">8", "8% 초과"),
    )),
    _field("insulin", "인슐린", "Insulin", "Steady", options=(
        ("No", "사용 안 함"), ("Down", "감량"), ("Steady", "유지"), ("Up", "증량"),
    )),
    _field("change", "당뇨약 변경", "Change of medications", "Ch", options=(
        ("No", "변경 없음"), ("Ch", "변경함"),
    )),
    _field("diabetesMed", "당뇨약 처방", "Diabetes medication", "Yes", options=(
        ("No", "아니요"), ("Yes", "예"),
    )),
)

DIABETES_GROUPS = (
    ("기본 정보", ("age", "admission_type_id")),
    ("입원·진료", ("time_in_hospital", "num_lab_procedures", "num_procedures", "num_medications", "number_diagnoses")),
    ("지난 1년 이용", ("number_outpatient", "number_emergency", "number_inpatient")),
    ("혈당 검사", ("max_glu_serum", "A1Cresult")),
    ("당뇨 투약", ("insulin", "change", "diabetesMed")),
)


@dataclass(frozen=True)
class Mode:
    key: str                # URL · 폼의 dataset 값이자 검색 API 의 DB 이름
    name: str               # 화면 이름
    title: str              # 데이터셋 정식 이름
    fields: tuple
    groups_spec: tuple
    env: str
    default_dir: Path
    default_dim: int
    ckks: bool              # 로컬 CKKS Client/Server 경로 지원 여부

    @property
    def field_count(self) -> int:
        return len(self.fields)

    @property
    def lead(self) -> str:
        return f"{self.title} 데이터의 의료 특징 {self.field_count}개를 사용합니다."

    def pipeline_dir(self) -> Path:
        return Path(os.environ.get(self.env) or self.default_dir)

    def groups(self) -> list[dict]:
        by_key = {f["key"]: f for f in self.fields}
        return [{"title": title, "fields": [by_key[k] for k in keys]} for title, keys in self.groups_spec]

    def form_values(self, *, example: bool = False) -> dict[str, str]:
        return {f["key"]: f["example"] if example else "" for f in self.fields}


MODES: dict[str, Mode] = {
    "heart": Mode(
        key="heart", name="심장질환", title="UCI Heart Disease",
        fields=heart_fields.FIELDS, groups_spec=heart_fields.GROUPS,
        env="VEIL_PIPELINE_DIR", default_dir=WEBUI_DIR / ".pipeline-data", default_dim=32, ckks=True,
    ),
    "diabetes": Mode(
        key="diabetes", name="당뇨", title="UCI Diabetes 130-US Hospitals",
        fields=DIABETES_FIELDS, groups_spec=DIABETES_GROUPS,
        env="VEIL_DIABETES_PIPELINE_DIR", default_dir=WEBUI_DIR / ".pipeline-data-diabetes", default_dim=64, ckks=False,
    ),
}
DEFAULT = "heart"


def get(key: str | None) -> Mode:
    """모르는 값이면 기본(heart). 화면 주소의 ?dataset= 과 폼의 dataset 값을 받는다."""
    return MODES.get(str(key or "").strip().lower(), MODES[DEFAULT])
