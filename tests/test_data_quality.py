"""실제 패널 품질 테스트 — 대회 제공 데이터 필요 (없으면 건너뜀).

    BIGCON_ROOT=<data/processed가 있는 프로젝트 폴더> pytest tests/test_data_quality.py

점검 항목: 키 유일성, 격자 완전성, 마스킹 셀 = 결측(0 아님), 결측 허용 범위,
고객 세분 합계 보존, 원천 → 패널 지역·일 합계 보존, 기상 결합, 보고서 호우일 수 고정.
"""
import numpy as np
import pandas as pd
import pytest

import config as C

DAYS = len(pd.date_range(C.ANALYSIS_START, C.ANALYSIS_END, freq="D"))  # 184


def _read(root, name):
    return pd.read_csv(root / "data" / "processed" / name, parse_dates=["date"], encoding="utf-8-sig")


@pytest.fixture(scope="module")
def daily(data_root):
    return _read(data_root, "panel_daily.csv")


@pytest.fixture(scope="module")
def slot(data_root):
    return _read(data_root, "panel_slot.csv")


# ------------------------------------------------------------------ 키·격자
def test_daily_key_is_unique(daily):
    assert not daily.duplicated(["date", "region", "MCT_RY_CD"]).any()


def test_slot_key_is_unique(slot):
    assert not slot.duplicated(["date", "region", "MCT_RY_CD", "TIME_GB"]).any()


def test_grid_is_complete(daily):
    """지역 × 업종마다 분석 기간 184일이 모두 있어야 '행 없음'이 observed = 0으로 드러난다."""
    n = daily.groupby(["region", "MCT_RY_CD"]).date.nunique()
    assert (n == DAYS).all(), n[n != DAYS].head()
    assert daily.date.min() == pd.Timestamp(C.ANALYSIS_START)
    assert daily.date.max() == pd.Timestamp(C.ANALYSIS_END)


# ------------------------------------------------------------------ 마스킹·결측
def test_masked_cells_are_missing_not_zero(daily):
    masked = daily[daily.observed == 0]
    assert masked.sales.isna().all(), "마스킹된 날의 매출이 0 등으로 채워짐"
    assert daily.loc[daily.observed == 1, "sales"].notna().all()


def test_reliable_industries_meet_coverage(daily):
    """reliable = 1 업종은 관측일 비율 90% 이상이어야 한다 (결측 허용 범위)."""
    rel = daily[daily.reliable == 1]
    cov = rel.groupby(["region", "MCT_RY_CD"]).observed.mean()
    assert (cov >= C.MIN_COVERAGE).all(), cov[cov < C.MIN_COVERAGE]


def test_customer_split_preserves_total(daily):
    o = daily[daily.observed == 1]
    parts = o.sales_local + o.sales_visitor + o.sales_unknown
    assert np.allclose(parts, o.sales, rtol=1e-9)


# ------------------------------------------------------------------ 원천 → 패널 합계 보존
def test_region_daily_totals_match_source(daily, data_root):
    """원천 데이터2의 지역 × 일 매출 합계가 패널에서 그대로 보존되는가 (업종 분류·격자 결합 중 누락·중복 없음)."""
    src = pd.read_csv(data_root / C.CARD_DIR.name / C.CARD2_PATH.name, sep="\t", encoding=C.CARD_ENCODING,
                      usecols=["TA_YMD", "MCT_SGG_CD", "TS_AT"], dtype={"TA_YMD": str})
    src_tot = src.groupby(["TA_YMD", "MCT_SGG_CD"]).TS_AT.sum()
    src_tot.index = src_tot.index.set_names(["date", "region"])
    src_tot.index = src_tot.index.set_levels(pd.to_datetime(src_tot.index.levels[0], format="%Y%m%d"), level=0)
    pan_tot = daily.groupby(["date", "region"]).sales.sum()
    joined = pd.concat([src_tot.rename("src"), pan_tot.rename("panel")], axis=1)
    assert joined.notna().all().all()
    assert np.allclose(joined.src, joined.panel, rtol=1e-9)


# ------------------------------------------------------------------ 기상 결합·보고 수치
def test_weather_joined_for_every_row(daily, slot):
    for col in ["tmax", "rain", "heavy_rain"]:
        assert daily[col].notna().all(), col
    assert slot.slot_rain.notna().all()


def test_heavy_rain_day_counts_match_report(daily):
    """보고서(docs/metric_definitions.md 1절)의 30mm 호우일 수: 춘천 18일, 강남 15일."""
    days = daily.drop_duplicates(["region", "date"]).groupby("region").heavy_rain.sum()
    assert days.to_dict() == {"강원 춘천시": 18, "서울 강남구": 15}
