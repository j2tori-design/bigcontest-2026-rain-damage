"""정제·결합 규칙 테스트 — 합성 데이터만 사용 (대회 데이터 불필요, CI에서 실행)."""
import numpy as np
import pandas as pd
import pytest

import config as C
from conftest import load

card = load("02_build_card_panel")
panel = load("03_build_panel")
weather = load("01_fetch_weather")

DATA2_COLS = ["TA_YMD", "MCT_SGG_CD", "MCT_RY_CD", "CLN_SGG_CD", "SEX_CCD", "AGE_CCD", "TS_AT", "USE_CNT"]
DATA1_COLS = ["TA_YMD", "TIME_GB", "MCT_SGG_CD", "MCT_RY_CD", "SEX_CCD", "AGE_CCD", "TS_AT", "USE_CNT"]


def write_card(path, cols, rows):
    """원천과 같은 형식(cp949, 탭 구분)으로 합성 카드 파일을 쓴다."""
    pd.DataFrame(rows, columns=cols).to_csv(path, sep="\t", index=False, encoding="cp949")
    return path


@pytest.fixture
def three_days(monkeypatch):
    monkeypatch.setattr(C, "ANALYSIS_START", "2025-07-01")
    monkeypatch.setattr(C, "ANALYSIS_END", "2025-07-03")


# ------------------------------------------------------------------ 업종 범위
def test_industry_table_has_unique_codes_and_known_scopes():
    t = C.industry_table()
    assert t.MCT_RY_CD.is_unique
    assert set(t.scope) == {"core", "essential", "large", "exclude"}


def test_extreme_and_non_climate_industries_are_excluded():
    scope = C.industry_table().set_index("MCT_RY_CD").scope
    for code in ["세금공과금", "ZZ_나머지", "결제대행(PG)", "보험"]:
        assert scope[code] == "exclude"
    assert (scope[scope.index.isin(C.INDUSTRY_GROUPS["의료"])] == "essential").all()


# ------------------------------------------------------------------ 카드 읽기
def test_read_card_strips_age_spaces(tmp_path):
    f = write_card(tmp_path / "d2.txt", DATA2_COLS,
                   [["20250701", "강원 춘천시", "한식", "강원", "여성", "20 대", 10000, 5]])
    df = card.read_card(f)
    assert df.AGE_CCD.tolist() == ["20대"]
    assert df.date.iloc[0] == pd.Timestamp("2025-07-01")


def test_read_card_rejects_unknown_region(tmp_path):
    f = write_card(tmp_path / "d2.txt", DATA2_COLS,
                   [["20250701", "부산 해운대구", "한식", "부산", "여성", "20대", 10000, 5]])
    with pytest.raises(ValueError, match="REGIONS"):
        card.read_card(f)


# ------------------------------------------------------------------ 마스킹 = 결측
def test_masked_day_is_missing_not_zero(tmp_path, monkeypatch, three_days):
    """7/2에 행이 없으면(5건 미만 마스킹) 매출은 0이 아니라 NaN, observed = 0."""
    rows = [
        ["20250701", "강원 춘천시", "한식", "강원", "여성", "30대", 50000, 6],
        ["20250703", "강원 춘천시", "한식", "강원", "여성", "30대", 70000, 7],
    ]
    monkeypatch.setattr(C, "CARD2_PATH", write_card(tmp_path / "d2.txt", DATA2_COLS, rows))
    daily = card.build_daily().set_index("date")
    assert len(daily) == 3
    assert daily.loc["2025-07-02", "observed"] == 0
    assert np.isnan(daily.loc["2025-07-02", "sales"])
    assert daily.loc["2025-07-01", "sales"] == 50000


def test_customer_split_preserves_total(tmp_path, monkeypatch, three_days):
    """현지 + 외지 + 정보없음 = 전체 매출 (세분 과정에서 금액이 새거나 겹치지 않음)."""
    rows = [
        ["20250701", "강원 춘천시", "한식", "강원", "여성", "30대", 50000, 6],
        ["20250701", "강원 춘천시", "한식", "서울", "남성", "40대", 30000, 5],
        ["20250701", "강원 춘천시", "한식", "정보없음", "남성", "60대", 20000, 5],
        ["20250701", "서울 강남구", "한식", "서울", "여성", "20대", 90000, 9],
    ]
    monkeypatch.setattr(C, "CARD2_PATH", write_card(tmp_path / "d2.txt", DATA2_COLS, rows))
    d = card.build_daily()
    d = d[d.observed == 1].set_index("region")
    cc = d.loc["강원 춘천시"]
    assert (cc.sales_local, cc.sales_visitor, cc.sales_unknown) == (50000, 30000, 20000)
    assert cc.sales_local + cc.sales_visitor + cc.sales_unknown == cc.sales
    assert d.loc["서울 강남구", "sales_local"] == 90000
    assert cc.sales_age60p == 20000


def test_slot_with_only_corporate_rows_has_missing_personal_sales(tmp_path, monkeypatch, three_days):
    rows = [
        ["20250701", "12_17", "서울 강남구", "한식", "법인", "법인", 80000, 5],
        ["20250701", "18_23", "서울 강남구", "한식", "남성", "30대", 40000, 5],
    ]
    monkeypatch.setattr(C, "CARD1_PATH", write_card(tmp_path / "d1.txt", DATA1_COLS, rows))
    s = card.build_slot()
    s = s[s.date == "2025-07-01"].set_index("TIME_GB")
    assert np.isnan(s.loc["12_17", "sales"]) and s.loc["12_17", "sales_corp"] == 80000
    assert s.loc["18_23", "sales"] == 40000 and s.loc["18_23", "sales_corp"] == 0
    assert s.loc["00_05", "observed"] == 0


# ------------------------------------------------------------------ 달력
def test_calendar_flags():
    cal = panel.calendar().set_index("date")
    assert len(cal) == 184
    assert cal.loc["2025-10-03", "is_holiday"] == 1
    assert cal.loc["2025-10-12", "chuseok_block"] == 1 and cal.loc["2025-10-13", "chuseok_block"] == 0
    assert cal.loc["2025-08-14", "pre_offday"] == 1  # 광복절 전날(목)
    assert cal.loc["2025-08-15", "pre_offday"] == 0  # 쉬는 날 자신은 아님
    assert cal.loc["2025-12-24", "special_day"] == 1


# ------------------------------------------------------------------ 기상 이벤트
def _daily(rain, snow_new=0.0, region="강원 춘천시"):
    n = len(rain)
    return pd.DataFrame({
        "region": region, "date": pd.date_range("2025-07-01", periods=n),
        "rain": rain, "tmax": 30.0, "tmin": 20.0, "feels_max": 30.0,
        "snow_new": snow_new, "snow_depth": 0.0,
    })


def test_heavy_rain_threshold_is_inclusive_at_30mm():
    d = weather.add_event_flags(_daily([29.9, 30.0, 80.0]))
    assert d.heavy_rain.tolist() == [0, 1, 1]


def test_rain_lag_does_not_cross_regions():
    d = pd.concat([_daily([50.0, 0.0], region="강원 춘천시"), _daily([0.0, 0.0], region="서울 강남구")])
    d = weather.add_event_flags(d).set_index(["region", "date"])
    assert d.loc[("강원 춘천시", pd.Timestamp("2025-07-02")), "heavy_rain_lag1"] == 1
    assert np.isnan(d.loc[("서울 강남구", pd.Timestamp("2025-07-01")), "heavy_rain_lag1"])


def test_snow_threshold_ignores_sensor_jitter():
    d = weather.add_event_flags(_daily([0.0, 0.0], snow_new=[0.1, 0.2]))
    assert d.snow.tolist() == [0, 1]


def test_new_snow_restored_from_hourly_depth():
    """일자료 적설이 공란(0)이어도 시간 적설심으로 신적설 = 당일 최대 − 전날 마지막 (음수는 0)."""
    depth = {"2025-12-01": [0, 1, 3, 3], "2025-12-02": [3, 5, 4, 4], "2025-12-03": [4, 4, 2, 2]}
    rows = []
    for day, vals in depth.items():
        for h, v in zip([0, 6, 12, 18], vals):
            rows.append({"region": "강원 춘천시", "time": pd.Timestamp(day) + pd.Timedelta(hours=h),
                         "ta": -2.0, "hm": 70.0, "ws": 1.0, "rn": 0.0, "snow_depth": float(v)})
    hourly = pd.DataFrame(rows)
    daily = pd.DataFrame({"region": "강원 춘천시", "date": pd.to_datetime(list(depth)),
                          "snow_new": 0.0, "snow_depth": 0.0})
    out, _ = weather.add_hourly_derived(daily, hourly)
    assert out.snow_new.tolist() == [3.0, 2.0, 0.0]
    assert out.snow_depth.tolist() == [3.0, 5.0, 4.0]
