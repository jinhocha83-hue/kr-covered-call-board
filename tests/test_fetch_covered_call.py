"""오프라인 단위 테스트 — 네트워크 없음."""
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from fetch_covered_call import (  # noqa: E402
    calc_notional_ratio,
    calc_period_returns,
    parse_toplus_product,
    merge_with_previous,
    option_notional,
    update_history,
)


def _rows(start_price, days=400, daily=0.001):
    base = datetime(2025, 1, 1)
    return [
        {"date": base + timedelta(days=i), "close": start_price * (1 + daily) ** i}
        for i in range(days)
    ]


def test_history_alignment_after_trim():
    history = {"dates": [], "series": {}}
    names = {"A": "종목A", "B": "종목B"}
    for i in range(120):
        d = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
        history = update_history(history, d, {"A": float(i)}, names, keep=90)
        assert len(history["dates"]) <= 90
        for s in history["series"].values():
            assert len(s["ratios"]) == len(history["dates"])
    # 마지막 날짜의 A 비율은 마지막 입력값과 일치해야 한다 (정렬 유지)
    assert history["series"]["A"]["ratios"][-1] == 119.0
    # B는 한 번도 입력되지 않았으므로 전부 None
    assert all(v is None for v in history["series"].get("B", {"ratios": []})["ratios"])


def test_history_same_day_overwrite():
    h = update_history({"dates": [], "series": {}}, "2026-12-18", {"A": 10.0}, {"A": "a"})
    h = update_history(h, "2026-12-18", {"A": 20.0}, {"A": "a"})
    assert h["dates"] == ["2026-12-18"]
    assert h["series"]["A"]["ratios"] == [20.0]


def test_returns_with_dividends_and_alpha():
    price = _rows(100.0)
    bm = _rows(300.0, daily=0.0005)
    latest = price[-1]["date"]
    divs = [{"date": latest - timedelta(days=10), "div": 1.0}]
    r = calc_period_returns(price, divs, bm)
    assert r["1M"]["etf"] is not None
    assert r["1M"]["bm"] is not None
    assert abs(r["1M"]["alpha"] - (r["1M"]["etf"] - r["1M"]["bm"])) < 0.011
    # PR은 분배 제외, TR은 분배 합산이라 TR이 PR보다 높아야 한다
    assert r["1M"]["etf"] == r["1M"]["etf_pr"]
    r0 = calc_period_returns(price, [], bm)
    assert r0["1M"]["etf_tr"] is None
    divs_long = [{"date": latest - timedelta(days=30 * i), "div": 1.0} for i in range(3)]
    assert calc_period_returns(price, divs_long, bm)["1M"]["etf_tr"] > r["1M"]["etf_pr"]


def test_returns_insufficient_data_is_none_not_zero():
    r = calc_period_returns([], [], [])
    assert all(v["etf"] is None and v["alpha"] is None for v in r.values())
    short = _rows(100.0, days=10)
    r2 = calc_period_returns(short, [], short)
    assert r2["12M"]["etf"] is None


def test_option_notional_kospi200_and_uncertain_single_stock():
    notional, unc = option_notional("코스피200 C 202612", -10, 400.0, {})
    assert notional == 10 * 250_000 * 400.0
    assert unc is False
    notional2, unc2 = option_notional("삼성전자 콜옵션", -100, 400.0, {"삼성전자": 70_000})
    assert notional2 == 100 * 10 * 70_000
    assert unc2 is True  # 승수 가정이라 불확실 표시
    notional3, unc3 = option_notional("알수없는종목 콜", -5, 400.0, {})
    assert notional3 is None and unc3 is True


def test_merge_preserves_previous_on_failure():
    prev = {"etfs": [{"ticker": "A", "name": "a", "notional_ratio": 42.0}]}
    new = [
        {"ticker": "A", "name": "a", "_failed": True, "stale_reason": "차단"},
        {"ticker": "B", "name": "b", "notional_ratio": 10.0},
    ]
    merged, failures = merge_with_previous(new, prev)
    assert failures == 1
    assert merged[0]["notional_ratio"] == 42.0 and merged[0]["stale"] is True
    assert merged[1]["stale"] is False


def test_merge_failure_without_previous_keeps_nulls():
    new = [{"ticker": "A", "name": "a", "_failed": True, "stale_reason": "x"}]
    merged, failures = merge_with_previous(new, None)
    assert failures == 1
    assert merged[0]["stale"] is True
    assert merged[0].get("notional_ratio") is None  # 추정값으로 채우지 않음


from fetch_covered_call import (  # noqa: E402
    parse_chart_rows,
    parse_etf_analysis,
    parse_market_value_eok,
)


def test_parse_market_value_eok():
    assert parse_market_value_eok("5조 176억") == 50176.0
    assert parse_market_value_eok("9,123억") == 9123.0
    assert parse_market_value_eok("") is None
    assert parse_market_value_eok(None) is None


def test_parse_chart_rows_sorted_and_dedup():
    payload = {"priceInfos": [
        {"localDate": "20261218", "closePrice": 14150.0},
        {"localDate": "20261211", "closePrice": 14000.0},
        {"localDate": "20261218", "closePrice": 14150.0},
        {"localDate": "bad", "closePrice": 1},
    ]}
    rows = parse_chart_rows(payload)
    assert [r["close"] for r in rows] == [14000.0, 14150.0]
    assert parse_chart_rows({}) == []


def test_parse_etf_analysis_nulls_not_zero():
    out = parse_etf_analysis({
        "marketValue": "5조 176억", "totalFee": 0.39,
        "dividend": {"dividendYieldTtm": 24.11, "dividendPerShareTtm": 3421},
        "assetPortfolioList": [{"detailTypeCode": "EQUITY", "weight": 98.62}],
        "listedDate": "20241203",
    })
    assert out["market_cap_eok"] == 50176.0
    assert out["ter_pct"] == 0.39 and out["ann_div_rate"] == 24.11
    assert out["stock_ratio"] == 98.62
    empty = parse_etf_analysis({})
    assert empty["ter_pct"] is None and empty["ann_div_rate"] is None


def test_merge_does_not_preserve_sample_values():
    prev = {"is_sample": True,
            "etfs": [{"ticker": "A", "name": "a", "notional_ratio": 42.0}]}
    new = [{"ticker": "A", "name": "a", "_failed": True, "stale_reason": "x"}]
    merged, failures = merge_with_previous(new, prev)
    assert failures == 1
    assert merged[0].get("notional_ratio") is None  # 샘플 수치를 남기지 않음


def test_parse_toplus_product():
    html = (
        r'\"holdings\":{\"baseDate\":\"2026-12-18\",\"closeDate\":\"2026-12-17\",'
        r'\"holdings\":[{\"name\":\"삼성전자\",\"weight\":27.07},'
        r'{\"name\":\"코스피위클리M C 2612W3   792.5\",\"weight\":-0.05},'
        r'{\"name\":\"코스피200 C 202701   930.0\",\"weight\":-0.01}],'
        r'\"stockByTicker\":[]} '
        r'\"assetComposition\":[{\"label\":\"주식\",\"weight\":98.62}] '
        r'\"dist\":{\"baseDate\":\"2026-12-16\",\"history\":['
        r'{\"baseDate\":\"2026-12-15\",\"payDate\":\"2026-12-17\",\"amount\":312,\"rate\":2.2345}'
        r'],\"yearly\":[]} 순자산 총액 49,043억 원'
    )
    out = parse_toplus_product(html)
    assert out["div_history"][0]["amount"] == 312.0
    assert out["net_asset_eok"] == 49043.0
    assert len(out["opt_positions"]) == 2
    weekly, regular = out["opt_positions"]
    # 위클리M은 미니가 아니라 월요일 만기 위클리 — 승수 250,000원
    assert weekly["multiplier"] == 250_000 and weekly["contracts"] is None
    assert regular["multiplier"] == 250_000 and regular["strike"] == 930.0


def test_calc_notional_ratio_requires_contracts():
    pos = [{"name": "코스피위클리M C 2612W3 792.5", "contracts": None,
            "multiplier": 250_000}]
    ratio, basis = calc_notional_ratio(pos, 785.36, 1_418_076_856)
    assert ratio is None and "계약수" in basis["missing"]
    # 498400 실데이터 (2026-12-18 삼성 PDF): 계약수 합계 0.62/CU,
    # 1CU 가치 1,418,076,856원, KOSPI200 785.36 -> 8.58%
    pos = [
        {"name": "코스피위클리M C 2612W3 792.5", "contracts": -0.25,
         "multiplier": 250_000},
        {"name": "코스피위클리M C 2612W3 790.0", "contracts": -0.37,
         "multiplier": 250_000},
    ]
    ratio, basis = calc_notional_ratio(
        pos, 785.36, 1_418_076_856,
        denominator_basis="1CU PDF 평가금액 합계 (samsungfund.com)")
    assert ratio == 8.58
    assert basis["denominator_won"] == 1_418_076_856


from fetch_covered_call import classify_option, parse_samsung_pdf  # noqa: E402


def test_classify_option_weekly_m_is_not_mini():
    # M = Monday 만기 위클리옵션, 승수는 월물과 같은 250,000원
    assert classify_option("코스피위클리M C 2612W3 792.5") == ("KOSPI200", 250_000, True)
    assert classify_option("코스피위클리T C 2612W4 792.5") == ("KOSPI200", 250_000, True)
    assert classify_option("코스피200 C 202701 930.0") == ("KOSPI200", 250_000, True)
    assert classify_option("미니코스피200 C 202701 930.0") == ("KOSPI200", 50_000, True)
    assert classify_option("삼성전자 C 202701 200000")[2] is False


def test_parse_samsung_pdf_cu_basis():
    # 498400 삼성 PDF 응답 축약본 (2026-12-18 실응답 값)
    payload = {"pdf": {"gijunYMD": "20261218", "totalCnt": "202", "list": [
        {"secNm": "원화예금", "applyQ": "5759331", "evalA": "5759331",
         "ratio": None, "itmNo": "KRD010010001"},
        {"secNm": "삼성전자", "applyQ": "2148", "evalA": "384492000",
         "ratio": "27.14", "itmNo": "005930"},
        {"secNm": "코스피위클리M C 2612W3   792.5", "applyQ": "-0.25",
         "evalA": "-828125", "ratio": "0.06", "itmNo": "KR4BAFCB7920"},
        {"secNm": "코스피위클리M C 2612W3   790.0", "applyQ": "-0.37",
         "evalA": "-1382875", "ratio": "0.1", "itmNo": "KR4BAFCB7904"},
    ]}}
    out = parse_samsung_pdf(payload)
    assert out["base_date"] == "20261218" and out["rows"] == 4
    # 분모는 전체 순자산이 아니라 PDF 평가금액 합계 = 1CU 가치
    assert out["cu_value_won"] == 5759331 + 384492000 - 828125 - 1382875
    assert [p["contracts"] for p in out["opt_positions"]] == [-0.25, -0.37]
    assert all(p["multiplier"] == 250_000 for p in out["opt_positions"])
    # 프리미엄 비중은 1CU 가치 기준 (삼성 ratio 0.06/0.10과 부호·크기 정합)
    assert out["opt_positions"][0]["premium_weight"] < 0
    assert abs(out["opt_positions"][0]["premium_weight"]) < 0.3


def test_parse_samsung_pdf_empty_raises():
    import pytest

    with pytest.raises(ValueError):
        parse_samsung_pdf({"pdf": {"list": []}})
    with pytest.raises(ValueError):
        parse_samsung_pdf({})


from fetch_covered_call import parse_naver_component  # noqa: E402


def test_parse_naver_component_contracts():
    # 475720 RISE 200위클리커버드콜 네이버 ETFComponent 축약본 (2026-12-18 실응답)
    rows = [
        {"componentName": "삼성전자", "cuUnitQuantity": "654.0000",
         "evalAmount": "117066000", "referenceDate": "2026-12-18",
         "componentIsinCode": "KR7005930003"},
        {"componentName": "코스피위클리M C 2612W3   795.0",
         "cuUnitQuantity": "-0.7900", "evalAmount": "-2429250",
         "referenceDate": "2026-12-18", "componentIsinCode": "KR4BAFCB7953"},
        {"componentName": "코스피위클리M C 2612W3   792.5",
         "cuUnitQuantity": "-0.7900", "evalAmount": "-2616875",
         "referenceDate": "2026-12-18", "componentIsinCode": "KR4BAFCB7920"},
        {"componentName": "한국콜마", "cuUnitQuantity": "3.0000",
         "evalAmount": "416100", "referenceDate": "2026-12-18",
         "componentIsinCode": "KR7161890009"},
    ]
    out = parse_naver_component(rows)
    assert out["base_date"] == "2026-12-18" and out["rows"] == 4
    assert len(out["opt_positions"]) == 2  # 한국콜마는 옵션 아님
    assert sum(abs(p["contracts"]) for p in out["opt_positions"]) == 1.58
    assert all(p["multiplier"] == 250_000 for p in out["opt_positions"])
    cu = 117066000 - 2429250 - 2616875 + 416100
    assert out["cu_value_won"] == cu
    ratio, basis = calc_notional_ratio(out["opt_positions"], 786.37, cu)
    assert ratio == round(1.58 * 250_000 * 786.37 / cu * 100, 2)


def test_parse_naver_component_empty_raises():
    import pytest
    with pytest.raises(ValueError):
        parse_naver_component([])


from fetch_covered_call import classify_option  # noqa: E402


def test_classify_foreign_options():
    assert classify_option("SPXW US 12/17/26 C7050 Index") == ("SP500", 100, True)
    assert classify_option("NDXP US 12/17/26 C26520 Index") == ("NASDAQ100", 100, True)
    assert classify_option("XSP US 12/17/26 C690") == ("XSP", 100, True)
    assert classify_option("MPC US 12/18/26 C360 Equity") == ("MPC", 100, True)
    under, mult, confirmed = classify_option("QHTWZ6C3 25750 INDEX")
    assert under == "NASDAQ100" and not confirmed  # 승수 가정, 미확정 표시


def test_calc_notional_ratio_foreign_with_fx():
    positions = [{"name": "SPXW US 12/17/26 C7050 Index", "contracts": -1.02,
                  "underlying": "SP500", "multiplier": 100,
                  "multiplier_confirmed": True}]
    ratio, basis = calc_notional_ratio(
        positions, 786.37, 797_884_510, fx_usdkrw=1470.0,
        index_prices={"SP500": 7196.6})
    assert ratio == round(1.02 * 100 * 7196.6 * 1470.0 / 797_884_510 * 100, 2)
    # 환율 없으면 추정하지 않고 None
    ratio2, basis2 = calc_notional_ratio(
        positions, 786.37, 797_884_510, index_prices={"SP500": 7196.6})
    assert ratio2 is None and "환율" in basis2["missing"]


def test_parse_naver_component_foreign_and_cash_excluded():
    rows = [
        {"componentName": "애플", "cuUnitQuantity": "100.0000",
         "evalAmount": "400000000", "referenceDate": "2026-12-18"},
        {"componentName": "SPXW US 12/17/26 C7050 Index",
         "cuUnitQuantity": "-1.0200", "evalAmount": "-1165941",
         "referenceDate": "2026-12-18"},
        {"componentName": "원화현금", "cuUnitQuantity": "-1558583.0000",
         "evalAmount": "-1558583", "referenceDate": "2026-12-18"},
    ]
    out = parse_naver_component(rows)
    assert len(out["opt_positions"]) == 1
    assert out["opt_positions"][0]["underlying"] == "SP500"


from fetch_covered_call import MASTER, filter_by_market_cap  # noqa: E402


def test_universe_excludes_synthetic():
    tickers = {m["ticker"] for m in MASTER}
    assert not tickers & {"0089C0", "480030", "494210", "441680"}
    assert all("합성" not in m["name"] for m in MASTER)


def test_filter_by_market_cap_1000_eok():
    etfs = [
        {"ticker": "A", "name": "a", "market_cap_eok": 999.9},
        {"ticker": "B", "name": "b", "market_cap_eok": 1000.0},
        {"ticker": "C", "name": "c", "market_cap_eok": None},
        {"ticker": "D", "name": "d", "market_cap_eok": 1502.0},
    ]
    kept, excluded = filter_by_market_cap(etfs)
    assert [e["ticker"] for e in kept] == ["B", "C", "D"]  # 경계 1,000억은 유지
    assert [x["ticker"] for x in excluded] == ["A"]


from fetch_covered_call import calc_otm_pct  # noqa: E402


def test_tr_pr_split_and_insufficient_div_history():
    price = _rows(100.0, days=400, daily=0.0)
    bm = _rows(300.0, days=400, daily=0.0)
    latest = price[-1]["date"]
    divs = [{"date": latest - timedelta(days=30 * i), "div": 1.0} for i in range(14)]
    r = calc_period_returns(price, divs, bm)
    assert r["12M"]["etf_pr"] == 0.0
    assert r["12M"]["etf_tr"] is not None and r["12M"]["etf_tr"] > 0
    # 분배 이력이 최근 1건뿐이면 12M TR은 null (추정 금지)
    r2 = calc_period_returns(price, divs[:1], bm)
    assert r2["12M"]["etf_tr"] is None and r2["12M"]["etf_pr"] == 0.0


def test_calc_otm_pct_weighted():
    pos = [{"strike": 792.5, "contracts": -0.25, "underlying": "KOSPI200"},
           {"strike": 790.0, "contracts": -0.37, "underlying": "KOSPI200"}]
    assert calc_otm_pct(pos, kospi200=790.88) == round(
        (0.25 * (792.5 / 790.88 - 1) + 0.37 * (790.0 / 790.88 - 1)) / 0.62 * 100, 2)
    assert calc_otm_pct([], kospi200=790.88) is None
    sp = [{"strike": 7050, "contracts": -1.0, "underlying": "SP500"}]
    assert calc_otm_pct(sp, index_prices={"SP500": 7000}) == round((7050 / 7000 - 1) * 100, 2)
