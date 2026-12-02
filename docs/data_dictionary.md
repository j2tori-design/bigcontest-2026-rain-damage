# 데이터 사전

분석 기본 테이블은 **`panel_daily` (grain: 일자 × 지역 × 업종)** 입니다.
시간대 분석용 `panel_slot`은 여기에 6시간 시간대(`TIME_GB`)가 하나 더 붙습니다.
모든 테이블은 `src/`의 스크립트가 원천에서 다시 만들며, 대회 제공 데이터로 만든 테이블은 저장소에 없습니다.

```mermaid
flowchart LR
    subgraph 원천
        R1["신한카드 데이터2<br/>일×지역×업종×거주지×성×연령"]
        R2["신한카드 데이터1<br/>일×시간대×지역×업종×성×연령"]
        R3["기상청 ASOS<br/>일·시간 자료"]
        R4["서울 지하철 승하차<br/>역×일"]
        R5["SK 유동인구<br/>50m 격자×월"]
    end
    R1 -->|02| CD["card_daily"]
    R2 -->|02| CS["card_slot"]
    CD -->|02| IC["industry_coverage<br/>(reliable 판정)"]
    IC --> CD
    IC --> CS
    R3 -->|01| WD["weather_daily"]
    R3 -->|01| WS["weather_slot"]
    CD -->|03| PD["panel_daily"]
    WD -->|03| PD
    CS -->|03| PS["panel_slot"]
    WS -->|03| PS
    WD -->|03| PS
    R4 -->|10| SD["subway_daily"]
    R5 -->|08| SK["sk_block_exposure"]
```

## 1. 원천

| 원천 | 단위 (grain) | 기간 | 갱신 주기 | 인코딩·형식 | 비고 |
|---|---|---|---|---|---|
| 신한카드 데이터2 (대회 제공) | 일 × 가맹점 시군구 × 업종(90) × 고객 거주 시도 × 성 × 연령 | 2025-07-01 ~ 12-31 | 대회 1회 배포 | cp949, 탭 구분 | 법인 제외. **결제 5건 미만 셀은 행 자체가 삭제(마스킹)** |
| 신한카드 데이터1 (대회 제공) | 일 × 6시간대 × 시군구 × 업종 × 성 × 연령 | 같음 | 대회 1회 배포 | cp949, 탭 구분 | 법인 포함(`SEX_CCD = '법인'`) |
| 기상청 ASOS (공공) | 지점(108 서울, 101 춘천) × 일 / 시간 | 2025-06-28 ~ 2026-01-01 | 일 1회 (API) | JSON → 원본 그대로 `data/external/kma_asos/` | 강남구는 ASOS가 없어 서울(108) 사용. 춘천 일자료 적설은 공란 → 시간 자료로 복원 |
| 서울 지하철 승하차 OA-12914 (공공) | 역 × 일 | 2025-07 ~ 12 | 월 1회 파일 | CSV | 교통카드 기준. 춘천 6개 역, 강남구 25개 역 |
| SK텔레콤 유동인구 (대회 제공) | 50m 격자 × 월 (요일·시간대·성연령별 일평균) | 2025-07 ~ 12 | 월 1회 | UTF-8 BOM, `\|` 구분 | **12월 파일은 모든 행이 정확히 2번 들어 있음** → `drop_duplicates()` (08) |

## 2. 패널 테이블

### `card_daily` → `panel_daily` (02, 03)

| 컬럼 | 역할 | 정의 |
|---|---|---|
| `date`, `region`, `MCT_RY_CD` | **키** | 일자, 가맹점 지역(`서울 강남구` / `강원 춘천시`), 업종 코드. 세 개 조합이 유일해야 함 (03에서 assert) |
| `ind_group`, `scope` | 차원 | 업종군(12개)과 분석 범위 (`src/config.py`의 `INDUSTRY_GROUPS`) |
| `sales`, `cnt` | 측정값 | 그날 그 업종의 매출(원)·결제건수 합계. **`observed = 0`이면 NaN** |
| `sales_{local,visitor,unknown}` | 측정값 | 고객 거주지 기준 분해. 거주 시도 = 가맹점 시도 → `local`, 다르면 `visitor`, `정보없음` → `unknown` |
| `sales_{female,age60p,age10_30}` | 측정값 | 성·연령 세분 매출 |
| `cnt_*` | 측정값 | 위와 같은 세분의 결제건수 |
| `n_cells` | 품질 | 집계에 들어간 원천 행 수 |
| `observed` | 품질 | 그날 그 업종 행이 원천에 하나라도 있으면 1. 0이면 마스킹 등으로 **미관측** |
| `reliable` | 품질 | 관측일 비율 ≥ 0.90 그리고 일 결제건수 중앙값 ≥ 30 (`industry_coverage`에서 판정) |
| `dow`, `month`, `is_weekend`, `is_holiday`, `is_offday`, `pre_offday`, `chuseok_block`, `special_day`, `payday`, `trend` | 달력 차원 | 03 `calendar()`. 공휴일·추석 연휴(10/3~10/12)·특수일(12/24, 12/31)·급여일(10일, 25일) |
| `tmax`, `tmin`, `tavg`, `rain`, `rain_1h_max`, `snow_new`, `snow_depth`, `feels_max` … | 기상 차원 | `weather_daily`를 `(region, date)`로 결합. 분석 기간에 결측이 있으면 03이 실패 |
| `heavy_rain`, `heat33`, `snow`, `snow_cover`, `cold` 및 `*_lag1~3`, `*_lead1` | 기상 이벤트 | 아래 3절의 기준 |
| `log_sales`, `visitor_ratio` | 파생 | `log(sales)`, `sales_visitor / sales` |

- **격자 완성:** 지역별로 한 번이라도 등장한 업종 × 184일 전체 격자를 먼저 만들고 원천을 붙입니다(`complete_index`). 그래서 "행이 없는 날"이 `observed = 0`으로 드러납니다.
- **세분 컬럼의 0**은 "실제로 0"인지 "마스킹"인지 구분할 수 없습니다. 비율 지표는 합계 수준에서만 씁니다.

### `card_slot` → `panel_slot` (02, 03)

| 컬럼 | 역할 | 정의 |
|---|---|---|
| `date`, `region`, `MCT_RY_CD`, `TIME_GB` | **키** | `TIME_GB` ∈ `00_05`, `06_11`, `12_17`, `18_23` |
| `sales`, `cnt` | 측정값 | **개인** 결제 합계. 개인 결제 행이 없으면 NaN |
| `sales_corp`, `cnt_corp` | 측정값 | 법인 결제 (따로 보관) |
| `slot_*` | 기상 차원 | 같은 시간대의 시간 자료 집계 (`weather_slot`) |
| `day_*` | 기상 차원 | 그날의 일 자료 (`tmax`, `rain`, `heavy_rain` 등) |

### `industry_coverage` (02)

grain: 지역 × 업종. `coverage`(관측일 비율), `median_cnt`, `total_sales_100m`, `visitor_share`, `age60p_share`, `reliable`.

## 3. 업종 범위

| `scope` | 업종군 | config 코드 수 | 쓰임 |
|---|---|---|---|
| `core` | 외식, 주점·유흥, 식료품, 생활소매, 내구재, 생활서비스, 여가·숙박, 교육, 교통·연료 | 65 | **분석 대상 (소상공인)**. 데이터에 실제로 나타나는 것은 지역별 64개 |
| `essential` | 의료 | 5 | 민감도는 추정하지만 피해·지원 합계에서는 분리 |
| `large` | 대형·기관 (백화점, 종합병원, 면세점 등) | 7 | 비교용 |
| `exclude` | 세금공과금, `ZZ_나머지`, 보험, 통신요금, PG 등 | 14 | 기후와 무관한 납부·금융·온라인 성격. `ZZ_나머지`·세금공과금은 금액 1·2위 극단값 |

분석 기본 대상은 `scope == "core"` 이고 `reliable == 1` 인 행입니다.

## 4. 원천별 처리 규칙

| 문제 | 처리 | 위치 |
|---|---|---|
| 카드 원본 cp949, 연령 표기 공백 (`'20 대'`) | cp949로 읽고 공백 제거 | `02 read_card` |
| 설정에 없는 지역 코드 | 즉시 실패 | `02 read_card` |
| 설정에 없는 업종 | `미분류` / `exclude`로 두고 경고 | `02 attach_industry` |
| 5건 미만 마스킹 | 미관측일 매출은 0이 아닌 NaN | `02 complete_index` |
| 춘천 ASOS 일 적설 공란 | 신적설 = 당일 최대 적설심 − 전날 마지막 적설심 (음수는 0) | `01 add_hourly_derived` |
| ASOS 강수 공란 | 무강수(0)로 해석 | `01 fetch_asos` |
| SK 12월 2배 중복 | 완전 중복 행 제거 | `08` |
| 패널 키 중복, 기상 미결합 | assert로 실행 실패 | `03 main` |
