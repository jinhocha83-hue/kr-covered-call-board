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
    # 분배금이 수익률에 반영됐는지: 분배 없을 때보다 높아야 한다
    r0 = calc_period_returns(price, [], bm)
    assert r["1M"]["etf"] > r0["1M"]["etf"]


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
    mini, regular = out["opt_positions"]
    assert mini["multiplier"] == 50_000 and mini["contracts"] is None
    assert regular["multiplier"] == 250_000 and regular["strike"] == 930.0


def test_calc_notional_ratio_requires_contracts():
    pos = [{"name": "코스피위클리M C 2612W3 792.5", "contracts": None,
            "multiplier": 50_000}]
    ratio, basis = calc_notional_ratio(pos, 787.63, 49043.0)
    assert ratio is None and "계약수" in basis["missing"]
    pos[0]["contracts"] = -1000
    ratio, basis = calc_notional_ratio(pos, 787.63, 49043.0)
    assert ratio == 0.8  # 1000*50000*787.63 / (49043억) * 100
