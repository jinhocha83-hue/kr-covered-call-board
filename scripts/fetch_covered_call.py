#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
국내 주식형 커버드콜 ETF 9종목 보드 — 데이터 수집기 (신규 리포지토리용)

수집 경로: m.stock.naver.com API (네이버 금융 구 엔드포인트 finance.naver.com 은
410/404 로 사망해 교체함, 2026-12-18 실응답 확인).
- 현재가: GET m.stock.naver.com/api/stock/{code}/basic
- 시가총액·총보수·연분배율(TTM)·현물비중: GET .../api/stock/{code}/etfAnalysis
- 기간별 가격수익률(분배 제외)·KOSPI 200: GET api.stock.naver.com/chart/domestic/
  {item|index}/{code}?periodType=weekCandle (일봉은 약 110거래일만 제공돼 주봉 사용)
- 분배 이력·구성종목(PDF): to-plus.co.kr(한국투자신탁운용 투자플러스 TO+)
  상품 페이지 SSR 데이터. 최근 3개월 분배 이력, 콜옵션 매도 포지션
  (종목명·행사가·프리미엄 비중), 자산구성, 순자산 총액을 가져온다.
  단, to-plus 구성종목은 종목명과 비중(%)만 주고 수량·계약수가 없다.
- 콜옵션 매도 계약수 (9종목 전부, 2026-12-18 통합): 네이버증권
  ETF 구성종목(PDF) API
  GET stock.naver.com/api/domestic/detail/{code}/ETFComponent.
  로그인 없이, 해외 IP(이 수집 환경)에서도 9종목 전부 실응답을
  확인했다. cuUnitQuantity=1CU(설정단위) 기준 수량(옵션은 계약수,
  매도는 음수 소수), evalAmount=평가금액(원), referenceDate=기준일.
  분모는 전체 순자산이 아니라 PDF 평가금액 합계(=1CU 가치)다.
  삼성 3종목은 삼성자산운용 samsungfund.com PDF API 값과 계약수·
  평가금액이 정확히 일치함을 대조했다 (2026-12-18).
- 운용사 사이트 직접 수집은 해외 IP에서 차단/타임아웃이었다
  (미래에셋 403, KB·신한 접속 불가, 2026-12-18 실측). KRX
  정보데이터시스템 PDF(MDCSTAT05001)는 로그인 필요(LOGOUT 응답),
  SEIBro는 해외 IP 차단 공지, FunETF는 Cloudflare 403, ETF CHECK는
  WAF 차단이었다. 네이버 API가 막히면 삼성 3종목만 samsungfund.com
  PDF API로 폴백하고, 나머지는 추정하지 않고 None + 사유를 남긴다.

원칙
- 수집 실패 시 기존 data/latest.json 값을 보존하고 stale 로 표시한다.
  실패 종목을 추정값으로 채우지 않는다.
- 전 종목 실패면 종료 코드 1, 부분 실패는 0 (워크플로우에서 경고 처리).
- 확인 불가한 값은 0 이 아니라 None(null) 으로 두고 화면에 '-' 로 표시한다.
- 개별주식 콜옵션 명목금액은 승수 가정에 의존한다. 아래
  SINGLE_STOCK_OPTION_MULTIPLIER 주석 참조. 가정이 확인되지 않은 종목은
  notional_ratio_uncertain=True 로 표시해 화면에서 단정하지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
    ),
    "Referer": "https://m.stock.naver.com/",
}

# 종목코드 9개 — 상장 여부는 README의 '확인 필요' 항목 참조.
# benchmark: 기초지수. KOSPI200 이 아닌 종목의 Alpha 는 '참고 비교'다.
# samsung_fid: samsungfund.com 상품 ID (PDF 계약수 조회용, 삼성 3종목만).
# 2026-12-18 product-document API srchVal 검색으로 확인.
MASTER = [
    {"ticker": "498400", "toplus_code": "K55105EG3659", "samsung_fid": "2ETFP4", "name": "KODEX 200타겟위클리커버드콜", "issuer": "삼성",
     "strategy": "타겟위클리", "target_desc": "연 15% 타겟", "benchmark": "KOSPI200", "group": "국내"},
    {"ticker": "472150", "toplus_code": "K55301DY9046", "name": "TIGER 배당커버드콜액티브", "issuer": "미래에셋",
     "strategy": "액티브", "target_desc": "액티브 조절", "benchmark": "배당지수(참고)", "group": "국내"},
    {"ticker": "0219E0", "toplus_code": "K55105EX2080", "samsung_fid": "2ETFV8", "name": "KODEX 200커버드콜액티브", "issuer": "삼성",
     "strategy": "액티브", "target_desc": "액티브 조절", "benchmark": "KOSPI200", "group": "국내"},
    {"ticker": "498410", "toplus_code": "K55105EF7263", "samsung_fid": "2ETFP1", "name": "KODEX 금융고배당TOP10타겟위클리커버드콜", "issuer": "삼성",
     "strategy": "타겟위클리", "target_desc": "연 15% 타겟", "benchmark": "금융고배당(참고)", "group": "국내"},
    {"ticker": "475720", "toplus_code": "K55223E88442", "name": "RISE 200위클리커버드콜", "issuer": "KB",
     "strategy": "고정위클리", "target_desc": "100% 내외 고정", "benchmark": "KOSPI200", "group": "국내"},
    {"ticker": "0177R0", "toplus_code": "K55301ES2840", "name": "TIGER 반도체TOP10커버드콜액티브", "issuer": "미래에셋",
     "strategy": "액티브", "target_desc": "섹터 액티브", "benchmark": "반도체TOP10(참고)", "group": "국내"},
    {"ticker": "0094M0", "toplus_code": "K55223EM9762", "name": "RISE 코리아밸류업위클리고정커버드콜", "issuer": "KB",
     "strategy": "고정위클리", "target_desc": "100% 내외 고정", "benchmark": "코리아밸류업(참고)", "group": "국내"},
    {"ticker": "0167B0", "toplus_code": "K55210ES7153", "name": "SOL 200타겟위클리커버드콜", "issuer": "신한",
     "strategy": "타겟위클리", "target_desc": "연 15% 타겟", "benchmark": "KOSPI200", "group": "국내"},
    {"ticker": "0262B0", "toplus_code": "K55301EY0648", "name": "TIGER 200커버드콜액티브", "issuer": "미래에셋",
     "strategy": "액티브", "target_desc": "액티브 조절", "benchmark": "KOSPI200", "group": "국내"},
]

# 해외 기초자산 커버드콜 (2026-12-18 추가). TO+ 카탈로그 전수에서
# S&P500/나스닥100/배당다우존스 기초만 추리고, 종목코드는 TO+ 상품
# 페이지 ticker, 상장·기초지수는 m.stock etfAnalysis(etfBaseIndex)로
# 실확인했다. 제외: KODEX 미국S&P500배당귀족커버드콜(배당귀족 지수),
# ACE 미국배당퀄리티+커버드콜액티브, PLUS 미국배당증가성장주데일리커버드콜
# (배당다우존스 100이 아님), TIGER 코리아배당다우존스(국내).
# benchmark_key: Alpha 비교 지수. 배당다우존스 100 지수 시계열은
# 네이버에서 못 찾아 S&P500 참고 비교(alpha_is_reference)로 둔다.
MASTER += [
    # S&P500
    {"ticker": "0005A0", "toplus_code": "K55105EG1950", "name": "KODEX 미국S&P500데일리커버드콜OTM", "issuer": "삼성",
     "strategy": "데일리", "target_desc": "1% OTM 데일리", "benchmark": "S&P500", "group": "S&P500", "benchmark_key": "SP500"},
    {"ticker": "0138T0", "toplus_code": "K55223EP9769", "name": "RISE 미국S&P500데일리고정커버드콜", "issuer": "KB",
     "strategy": "고정데일리", "target_desc": "10% 고정 데일리", "benchmark": "S&P500", "group": "S&P500", "benchmark_key": "SP500"},
    {"ticker": "482730", "toplus_code": "K55301EB0231", "name": "TIGER 미국S&P500타겟데일리커버드콜", "issuer": "미래에셋",
     "strategy": "타겟데일리", "target_desc": "연 10% 타겟", "benchmark": "S&P500", "group": "S&P500", "benchmark_key": "SP500"},
    {"ticker": "441640", "toplus_code": "K55105DW2744", "name": "KODEX 미국배당커버드콜액티브", "issuer": "삼성",
     "strategy": "액티브", "target_desc": "개별주식 콜 매도", "benchmark": "S&P500", "group": "S&P500", "benchmark_key": "SP500"},
    # 나스닥100
    {"ticker": "494300", "toplus_code": "K55105EE2919", "name": "KODEX 미국나스닥100데일리커버드콜OTM", "issuer": "삼성",
     "strategy": "데일리", "target_desc": "101% 행사가 데일리", "benchmark": "나스닥100", "group": "나스닥100", "benchmark_key": "NASDAQ100"},
    {"ticker": "486290", "toplus_code": "K55301EB5578", "name": "TIGER 미국나스닥100타겟데일리커버드콜", "issuer": "미래에셋",
     "strategy": "타겟데일리", "target_desc": "연 15% 타겟", "benchmark": "나스닥100", "group": "나스닥100", "benchmark_key": "NASDAQ100"},
    {"ticker": "491620", "toplus_code": "K55223ED9417", "name": "RISE 미국테크100데일리고정커버드콜", "issuer": "KB",
     "strategy": "고정데일리", "target_desc": "테크100 90% 참여", "benchmark": "테크100(참고)", "group": "나스닥100", "benchmark_key": "NASDAQ100", "alpha_reference": True},
    # 배당다우존스 (Dow Jones U.S. Dividend 100)
    {"ticker": "483290", "toplus_code": "K55105EA8589", "name": "KODEX 미국배당다우존스타겟커버드콜", "issuer": "삼성",
     "strategy": "타겟", "target_desc": "연 10% 타겟", "benchmark": "S&P500(참고)", "group": "배당다우존스", "benchmark_key": "SP500", "alpha_reference": True},
    {"ticker": "458750", "toplus_code": "K55301E27642", "name": "TIGER 미국배당다우존스타겟커버드콜1호", "issuer": "미래에셋",
     "strategy": "타겟", "target_desc": "연 3% 타겟", "benchmark": "S&P500(참고)", "group": "배당다우존스", "benchmark_key": "SP500", "alpha_reference": True},
    {"ticker": "458760", "toplus_code": "K55301E27659", "name": "TIGER 미국배당다우존스타겟커버드콜2호", "issuer": "미래에셋",
     "strategy": "타겟", "target_desc": "연 7% 타겟", "benchmark": "S&P500(참고)", "group": "배당다우존스", "benchmark_key": "SP500", "alpha_reference": True},
    {"ticker": "0008S0", "toplus_code": "K55301EG7256", "name": "TIGER 미국배당다우존스타겟데일리커버드콜", "issuer": "미래에셋",
     "strategy": "타겟데일리", "target_desc": "연 10% 타겟 데일리", "benchmark": "S&P500(참고)", "group": "배당다우존스", "benchmark_key": "SP500", "alpha_reference": True},
    {"ticker": "490600", "toplus_code": "K55223ED1166", "name": "RISE 미국배당100데일리고정커버드콜", "issuer": "KB",
     "strategy": "고정데일리", "target_desc": "배당100 90% 참여", "benchmark": "S&P500(참고)", "group": "배당다우존스", "benchmark_key": "SP500", "alpha_reference": True},
]
for _m in MASTER:
    _m.setdefault("benchmark_key", "KOSPI200")
    _m.setdefault("group", "국내")

# 합성형은 유니버스에서 제외한다 (2026-12-18 사용자 지시).
# 시가총액 1,000억원 미만 종목도 수집 시점에 보드에서 제외한다.
MIN_MARKET_CAP_EOK = 1000


def filter_by_market_cap(etfs, min_eok=MIN_MARKET_CAP_EOK):
    """시총 min_eok(억원) 미만 종목 제외. 시총 미확인(None)은 제외하지 않는다
    (수집 실패로 값을 모르는 종목을 규칙으로 지우지 않기 위함).
    반환: (유지 목록, 제외 목록[{ticker,name,market_cap_eok}])"""
    kept, excluded = [], []
    for e in etfs:
        cap = e.get("market_cap_eok")
        if cap is not None and cap < min_eok:
            excluded.append({"ticker": e.get("ticker"), "name": e.get("name"),
                             "market_cap_eok": cap,
                             "reason": f"시가총액 {cap:,.0f}억원 < {min_eok:,}억원"})
        else:
            kept.append(e)
    return kept, excluded

# 벤치마크 지수: 네이버 chart API. 해외는 chart/foreign/index/{code}
# (.INX=S&P500, .NDX=나스닥100, 2026-12-18 실응답 확인).
# ETF 수익률은 원화, 해외 지수는 달러 기준이라 Alpha에 환율 변동이
# 포함된다. 화면에 명시한다.
BENCHMARKS = {
    "KOSPI200": {"kind": "domestic", "code": "KPI200", "label": "KOSPI 200"},
    "SP500": {"kind": "foreign", "code": ".INX", "label": "S&P 500"},
    "NASDAQ100": {"kind": "foreign", "code": ".NDX", "label": "나스닥 100"},
}

# 옵션 승수 (2026-12-18 KRX 상품명세로 재확인)
# - KOSPI200 옵션 월물·위클리 모두 계약당 250,000원 × 지수.
#   종목명의 '코스피위클리M'은 미니가 아니라 월요일 만기 위클리옵션
#   (M=Monday, 목요일 만기는 위클리T)이며 거래승수는 월물과 같은
#   250,000원이다. 기존 코드가 위클리M을 미니(50,000원)로 잘못
#   분류하던 것을 바로잡았다. 실데이터 대조: 498400 PDF에서
#   위클리M 792.5 콜 평가금액 -828,125원 / 계약수 0.25 / 250,000
#   = 프리미엄 13.25pt로, 행사가·지수 수준과 정합한다
#   (50,000원이면 66.25pt로 비현실적).
# - 미니 KOSPI200 옵션(종목명에 '미니'): 계약당 50,000원 × 지수
# - 개별주식 옵션: 승수는 종목·시장별로 다르다. 여기서는 10주로 가정하지만
#   이는 확인되지 않은 가정이며, 개별주식 콜이 포함된 종목은
#   notional_ratio_uncertain=True 로 표시한다. 실제 승수는 KRX 상품 규격으로
#   확인한 뒤 이 상수를 종목별로 교체해야 한다.
KOSPI200_MULTIPLIER = 250_000
MINI_KOSPI200_MULTIPLIER = 50_000
SINGLE_STOCK_OPTION_MULTIPLIER = 10  # 가정값, 확인 필요

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
LATEST_PATH = os.path.join(DATA_DIR, "latest.json")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")


# ---------------------------------------------------------------- 순수 함수
def calc_period_returns(price_rows, div_rows, bm_rows):
    """기간별 TR 근사 수익률과 BM 수익률, Alpha.

    price_rows/bm_rows: [{"date": datetime, "close": float}] 오름차순
    div_rows: [{"date": datetime, "div": float}]
    데이터가 부족한 기간은 None 으로 둔다 (추정으로 채우지 않음).
    """
    periods = ["1M", "3M", "6M", "12M", "YTD"]
    empty = {p: {"etf": None, "etf_pr": None, "etf_tr": None,
                 "bm": None, "alpha": None, "alpha_tr": None} for p in periods}
    if not price_rows or not bm_rows:
        return empty
    latest_dt = price_rows[-1]["date"]
    latest_p = price_rows[-1]["close"]
    bm_upto = [r for r in bm_rows if r["date"] <= latest_dt]
    if not bm_upto:
        return empty
    latest_bm = bm_upto[-1]["close"]
    targets = {
        "1M": latest_dt - timedelta(days=30),
        "3M": latest_dt - timedelta(days=91),
        "6M": latest_dt - timedelta(days=182),
        "12M": latest_dt - timedelta(days=365),
        "YTD": datetime(latest_dt.year - 1, 12, 31),
    }
    out = {}
    for label, target in targets.items():
        past_p = [r for r in price_rows if r["date"] <= target]
        past_bm = [r for r in bm_rows if r["date"] <= target]
        if not past_p or not past_bm or past_p[-1]["close"] == 0 or past_bm[-1]["close"] == 0:
            out[label] = dict(empty[label])
            continue
        base_dt, base_p = past_p[-1]["date"], past_p[-1]["close"]
        base_bm = past_bm[-1]["close"]
        period_div = sum(d["div"] for d in div_rows if base_dt < d["date"] <= latest_dt)
        pr_ret = round((latest_p / base_p - 1) * 100, 2)
        # TR은 분배 이력이 기간 시작을 덮을 때만 산출한다.
        # 이력 최초 기준일이 기간 시작보다 31일 넘게 늦으면 부족으로 보고 null.
        div_covered = bool(div_rows) and min(d["date"] for d in div_rows) <= base_dt + timedelta(days=31)
        tr_ret = round(((latest_p + period_div - base_p) / base_p) * 100, 2) if div_covered else None
        bm_ret = round(((latest_bm - base_bm) / base_bm) * 100, 2)
        out[label] = {"etf": pr_ret, "etf_pr": pr_ret, "etf_tr": tr_ret,
                      "bm": bm_ret, "alpha": round(pr_ret - bm_ret, 2),
                      "alpha_tr": round(tr_ret - bm_ret, 2) if tr_ret is not None else None}
    return out


def update_history(history, today_str, ratios_by_ticker, names_by_ticker, keep=90):
    """history dict 기반 재구성으로 날짜-비율 정렬을 항상 유지한다.

    입력/출력 형식: {"dates": [...], "series": {ticker: {"name": str, "ratios": [...]}}}
    내부에서는 {ticker: {date: ratio}} 로 변환해 절단 후 다시 배열로 만든다.
    """
    by_ticker = {}
    dates = list(history.get("dates", []))
    for ticker, series in (history.get("series") or {}).items():
        ratios = series.get("ratios", [])
        by_ticker[ticker] = {
            d: ratios[i] for i, d in enumerate(dates) if i < len(ratios)
        }
    for ticker, ratio in ratios_by_ticker.items():
        by_ticker.setdefault(ticker, {})[today_str] = ratio
    all_dates = sorted({d for m in by_ticker.values() for d in m})[-keep:]
    series_out = {}
    for ticker, date_map in by_ticker.items():
        series_out[ticker] = {
            "name": names_by_ticker.get(ticker, ticker),
            "ratios": [date_map.get(d) for d in all_dates],
        }
    return {"dates": all_dates, "series": series_out}


def option_notional(name, qty, kospi200_val, stock_price_map):
    """콜옵션 1행의 명목금액과 불확실 여부. qty는 음수(매도) 전제."""
    abs_q = abs(qty)
    upper = name.upper()
    if "미니" in name or "MINI" in upper:
        return abs_q * MINI_KOSPI200_MULTIPLIER * kospi200_val, False
    # 코스피위클리M/T(월·목 만기 위클리)도 승수 250,000원 (미니 아님)
    if "코스피" in name or "KOSPI200" in upper or "200" in name:
        return abs_q * KOSPI200_MULTIPLIER * kospi200_val, False
    price = next((p for s, p in stock_price_map.items() if s in name), None)
    if price is None:
        return None, True  # 기초자산 가격 확인 불가 — 비중 단정 금지
    # 개별주식 승수는 가정값이므로 uncertain
    return abs_q * SINGLE_STOCK_OPTION_MULTIPLIER * price, True



# ---------------------------------------------------------- to-plus 파싱/계산
# to-plus.co.kr 상품 페이지는 Next.js SSR이라 RSC 페이로드 안에
# holdings(구성종목: name/weight만, 수량 없음), dist(분배 이력)가 들어 있다.
TOPLUS = "https://to-plus.co.kr/discover/etf/product"

# 콜옵션 종목명 패턴 예: "코스피위클리M C 2612W3   792.5", "코스피200 C 202701   930.0"
_OPT_RE = re.compile(r"^(?P<under>\S+)\s+C\s+(?P<expiry>\S+)\s+(?P<strike>[\d.]+)$")
# 해외 옵션 종목명 예: "SPXW US 12/17/26 C7050 Index", "NDXP US 12/17/26 C26520 Index",
# "XSP US 12/17/26 C690", "MPC US 12/18/26 C360 Equity" (개별주식),
# "QHTWZ6C3 25750 INDEX" (나스닥 계열 코드로 추정, 승수 미확정)
_FOREIGN_OPT_RE = re.compile(
    r"^(?P<sym>[A-Z]+) US (?P<expiry>\d{2}/\d{2}/\d{2}) C(?P<strike>[\d.]+)(?:\s+(?P<kind>Index|INDEX|Equity))?$")
_FOREIGN_CODE_RE = re.compile(r"^(?P<sym>[A-Z]{3,}[A-Z0-9]*)\s+(?P<strike>[\d.]+)\s+INDEX$")

# 해외 지수옵션 승수 (USD/포인트): SPX·SPXW·NDXP 모두 계약당 $100,
# XSP(미니 SPX)는 기초가 SPX/10이고 승수 $100, 개별주식 옵션은 100주.
US_INDEX_MULTIPLIER_USD = 100
US_STOCK_OPTION_SHARES = 100


def classify_option(name):
    """콜옵션 종목명 -> (기초자산, 승수, 승수확정여부). 모르면 (None, None, False).

    - 코스피위클리M/T: 월·목 만기 코스피200 위클리옵션, 승수 250,000원
      (M은 미니가 아니라 Monday. KRX 상품명세 확인, 2026-12-18)
    - 코스피200: 코스피200 옵션 월물, 승수 250,000원
    - 미니코스피200: 미니 옵션, 승수 50,000원
    - 개별주식: 승수는 종목별로 달라 가정값(10주)이며 확정 아님
    """
    fm = _FOREIGN_OPT_RE.match(name.strip())
    if fm:
        sym = fm.group("sym")
        if sym in ("SPX", "SPXW"):
            return "SP500", US_INDEX_MULTIPLIER_USD, True
        if sym == "XSP":
            return "XSP", US_INDEX_MULTIPLIER_USD, True
        if sym == "NDXP":
            return "NASDAQ100", US_INDEX_MULTIPLIER_USD, True
        if fm.group("kind") == "Equity":
            return sym, US_STOCK_OPTION_SHARES, True  # 개별주식 100주
        return sym, US_INDEX_MULTIPLIER_USD, False
    if _FOREIGN_CODE_RE.match(name.strip()):
        # QHTWZ6C3 등 코드형 나스닥 옵션으로 추정 — 승수 $100 가정, 미확정
        return "NASDAQ100", US_INDEX_MULTIPLIER_USD, False
    if "미니" in name:
        return "KOSPI200", MINI_KOSPI200_MULTIPLIER, True
    if "코스피" in name or "KOSPI200" in name.upper():
        return "KOSPI200", KOSPI200_MULTIPLIER, True
    return None, SINGLE_STOCK_OPTION_MULTIPLIER, False


def parse_toplus_product(html_text):
    """to-plus 상품 페이지 HTML -> 분배 이력·옵션 포지션·순자산 등.

    계약수·수량은 페이지에 없으므로 contracts=None으로 남긴다.
    """
    u = html_text.replace('\\"', '"')
    out = {"div_history": [], "opt_positions": [], "net_asset_eok": None,
           "holdings_base_date": None, "holdings_close_date": None,
           "asset_composition": []}
    m = re.search(r'"dist":\{"baseDate":"([^"]+)".*?"history":\[(.*?)\],"yearly"', u, re.S)
    if m:
        out["dist_base_date"] = m.group(1)
        for base, pay, amount, rate in re.findall(
                r'\{"baseDate":"([^"]+)","payDate":"([^"]+)","amount":([\d.]+),"rate":([\d.]+)',
                m.group(2)):
            out["div_history"].append({
                "base_date": base, "pay_date": pay,
                "amount": float(amount), "rate": float(rate)})
    m = re.search(r'"holdings":\{"baseDate":"([^"]+)","closeDate":"([^"]+)".*?'
                  r'"holdings":\[(.*?)\],"stockByTicker"', u, re.S)
    if m:
        out["holdings_base_date"], out["holdings_close_date"] = m.group(1), m.group(2)
        for name, weight in re.findall(r'\{"name":"([^"]+)","weight":(-?[\d.]+)\}', m.group(3)):
            om = _OPT_RE.match(name.strip()) or _FOREIGN_OPT_RE.match(name.strip()) or _FOREIGN_CODE_RE.match(name.strip())
            if om and float(weight) < 0:  # 음수 비중 = 매도 포지션
                under, mult, confirmed = classify_option(name)
                out["opt_positions"].append({
                    "name": name.strip(), "expiry": om.groupdict().get("expiry"),
                    "strike": float(om.group("strike")),
                    "premium_weight": float(weight),  # 프리미엄 평가액/순자산 %
                    "contracts": None,  # to-plus 미제공
                    "underlying": under, "multiplier": mult,
                    "multiplier_confirmed": confirmed})
    m = re.search(r'"assetComposition":\[(.*?)\]', u)
    if m:
        out["asset_composition"] = [
            {"label": a, "weight": float(b)}
            for a, b in re.findall(r'\{"label":"([^"]+)","weight":(-?[\d.]+)\}', m.group(1))]
    m = re.search(r"순자산 총액.*?([\d,]+(?:\.\d+)?)\s*억\s*원", u, re.S)
    if m:
        out["net_asset_eok"] = float(m.group(1).replace(",", ""))
    return out


def calc_notional_ratio(positions, underlying_price, denominator_won,
                        denominator_basis="순자산총액", fx_usdkrw=None,
                        index_prices=None, stock_prices=None):
    """명목 매도비중(%)과 계산 근거. 계약수가 하나라도 없으면 None.

    비중 = sum(|계약수| x 승수 x 기초가격) / 분모(원) x 100
    분모는 계약수 기준과 같아야 한다: PDF(1CU) 계약수면 분모는
    1CU 가치(PDF 평가금액 합계), 전체 보유 계약수면 순자산총액.
    해외 옵션은 승수가 USD 기준이라 기초가격(USD 지수/주가)에
    환율(fx_usdkrw)을 곱한다. XSP 기초가격은 S&P500/10.
    필요한 가격·환율이 없으면 추정하지 않고 None + 사유를 남긴다.
    """
    basis = {"formula": "sum(|contracts|*multiplier*underlying_price)/denominator*100",
             "underlying_price": underlying_price,
             "fx_usdkrw": fx_usdkrw,
             "index_prices": index_prices,
             "denominator_won": denominator_won,
             "denominator_basis": denominator_basis, "positions": positions}
    if not positions:
        basis["missing"] = "콜옵션 포지션 없음 (합성형이거나 PDF에 옵션 미보유)"
        return None, basis
    if any(p.get("contracts") is None for p in positions):
        basis["missing"] = "계약수 미제공 (to-plus 구성종목은 종목명·비중만 제공)"
        return None, basis
    if not denominator_won:
        basis["missing"] = "분모 없음"
        return None, basis
    index_prices = index_prices or {}
    stock_prices = stock_prices or {}
    notional = 0.0
    for pos in positions:
        under = pos.get("underlying")
        if under in (None, "KOSPI200"):
            price, fx = underlying_price, 1
        elif under in ("SP500", "NASDAQ100"):
            price, fx = index_prices.get(under), fx_usdkrw
        elif under == "XSP":
            sp = index_prices.get("SP500")
            price, fx = (sp / 10 if sp else None), fx_usdkrw
        else:  # 해외 개별주식 옵션 (underlying=티커)
            price, fx = stock_prices.get(under), fx_usdkrw
        if not price or not fx:
            basis["missing"] = f"기초가격 또는 환율 없음 ({pos['name']})"
            return None, basis
        pos["underlying_price_used"] = price
        notional += abs(pos["contracts"]) * pos["multiplier"] * price * fx
    basis["notional_won"] = round(notional)
    return round(notional / denominator_won * 100, 2), basis


def calc_otm_pct(positions, kospi200=None, index_prices=None, stock_prices=None):
    """계약수 가중평균 행사가 OTM 괴리율(%). (행사가/기초가격-1)*100.
    기초가격을 모르는 포지션은 제외하고, 전부 모르면 None."""
    index_prices = index_prices or {}
    stock_prices = stock_prices or {}
    num = den = 0.0
    for pos in positions or []:
        strike, contracts = pos.get("strike"), pos.get("contracts")
        if not strike or not contracts:
            continue
        under = pos.get("underlying")
        if under in (None, "KOSPI200"):
            price = kospi200
        elif under in ("SP500", "NASDAQ100"):
            price = index_prices.get(under)
        elif under == "XSP":
            sp = index_prices.get("SP500")
            price = sp / 10 if sp else None
        else:
            price = stock_prices.get(under)
        if not price:
            continue
        w = abs(contracts)
        num += w * (strike / price - 1) * 100
        den += w
    return round(num / den, 2) if den else None


# ------------------------------------------------- 삼성자산운용 PDF (계약수)
# GET samsungfund.com/api/v1/kodex/product-pdf/{fId}.do?gijunYMD=YYYY.MM.DD
# 응답: {"pdf": {"gijunYMD": "20261218", "totalCnt": "202", "list": [
#   {"secNm": "코스피위클리M C 2612W3   792.5", "applyQ": "-0.25",
#    "evalA": "-828125", "ratio": "0.06", "itmNo": "KR4BAFCB7920"}, ...]}}
# applyQ=1CU 기준 수량(옵션은 계약수, 매도는 음수), evalA=평가금액(원),
# ratio=비중(%) 절댓값(소수 2자리 반올림). 휴일 날짜를 넣어도 직전
# 영업일 데이터가 gijunYMD에 실제 기준일로 돌아온다 (2026-12-18 확인).
SAMSUNG_PDF_API = "https://www.samsungfund.com/api/v1/kodex/product-pdf"
# PDF 기준일이 이보다 오래되면 낡은 값으로 보고 계산하지 않는다
SAMSUNG_PDF_MAX_AGE_DAYS = 10


def parse_samsung_pdf(payload):
    """삼성 PDF JSON -> 콜옵션 매도 포지션(계약수 포함)과 1CU 가치.

    반환: {"base_date": "YYYYMMDD", "cu_value_won": float,
           "rows": int, "opt_positions": [...]}
    """
    pdf = (payload or {}).get("pdf") or {}
    rows = pdf.get("list") or []
    if not rows:
        raise ValueError("삼성 PDF 목록이 비어 있음")
    cu_value = 0.0
    positions = []
    for row in rows:
        try:
            eval_a = float(str(row.get("evalA")).replace(",", ""))
            qty = float(str(row.get("applyQ")).replace(",", ""))
        except (TypeError, ValueError):
            continue
        cu_value += eval_a
        name = str(row.get("secNm") or "").strip()
        om = _OPT_RE.match(name)
        if om and qty < 0:  # 음수 수량 = 매도 포지션
            under, mult, confirmed = classify_option(name)
            positions.append({
                "name": name, "expiry": om.group("expiry"),
                "strike": float(om.group("strike")),
                "contracts": qty,  # 1CU 기준 계약수 (매도 음수)
                "eval_won": eval_a,
                "underlying": under, "multiplier": mult,
                "multiplier_confirmed": confirmed})
    if cu_value <= 0:
        raise ValueError("삼성 PDF 평가금액 합계(1CU 가치)가 양수가 아님")
    for p in positions:
        # 프리미엄 비중은 같은 PDF의 1CU 가치로 나눠 계산 (to-plus의
        # 2자리 절삭값보다 정밀하고 분모 기준이 계약수와 일치)
        p["premium_weight"] = round(p["eval_won"] / cu_value * 100, 4)
    return {"base_date": pdf.get("gijunYMD"), "cu_value_won": cu_value,
            "rows": len(rows), "opt_positions": positions}


def fetch_samsung_pdf(fid, today=None):
    import requests

    today = today or datetime.now(KST)
    res = requests.get(
        f"{SAMSUNG_PDF_API}/{fid}.do",
        params={"gijunYMD": today.strftime("%Y.%m.%d")},
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                               "AppleWebKit/537.36 Chrome/130 Safari/537.36",
                 "Referer": f"https://www.samsungfund.com/etf/product/view.do?id={fid}"},
        timeout=25)
    res.raise_for_status()
    parsed = parse_samsung_pdf(res.json())
    base = parsed["base_date"]
    if base:
        age = (today.date() - datetime.strptime(base, "%Y%m%d").date()).days
        if age > SAMSUNG_PDF_MAX_AGE_DAYS:
            raise ValueError(f"삼성 PDF 기준일이 {age}일 전으로 오래됨 ({base})")
    return parsed


# ------------------------------------------- 네이버증권 ETF 구성종목(PDF)
# GET stock.naver.com/api/domestic/detail/{code}/ETFComponent
# 응답: [{componentName, cuUnitQuantity(1CU 수량, 옵션 매도는 음수),
#         evalAmount(평가금액 원), weight(%), referenceDate, ...}]
# 9종목 전부 해외 IP에서 실응답 확인 (2026-12-18). 삼성 3종목은
# samsungfund.com PDF와 계약수·평가금액 일치 대조 완료.
NAVER_COMPONENT_API = "https://stock.naver.com/api/domestic/detail"
PDF_MAX_AGE_DAYS = 10


def parse_naver_component(rows):
    """네이버 ETFComponent 응답 -> 콜옵션 매도 포지션(계약수)과 1CU 가치."""
    if not rows:
        raise ValueError("네이버 구성종목 목록이 비어 있음")
    cu_value = 0.0
    positions = []
    base_date = None
    for row in rows:
        try:
            eval_a = float(str(row.get("evalAmount")).replace(",", ""))
            qty = float(str(row.get("cuUnitQuantity")).replace(",", ""))
        except (TypeError, ValueError):
            continue
        cu_value += eval_a
        base_date = row.get("referenceDate") or base_date
        name = str(row.get("componentName") or "").strip()
        om = (_OPT_RE.match(name) or _FOREIGN_OPT_RE.match(name)
              or _FOREIGN_CODE_RE.match(name))
        if om and qty < 0 and "현금" not in name:  # 음수 수량 = 매도 포지션
            under, mult, confirmed = classify_option(name)
            positions.append({
                "name": name, "expiry": om.groupdict().get("expiry"),
                "strike": float(om.group("strike")),
                "contracts": qty,  # 1CU 기준 계약수 (매도 음수)
                "eval_won": eval_a,
                "isin": row.get("componentIsinCode"),
                "underlying": under, "multiplier": mult,
                "multiplier_confirmed": confirmed})
    if cu_value <= 0:
        raise ValueError("네이버 PDF 평가금액 합계(1CU 가치)가 양수가 아님")
    for pos in positions:
        pos["premium_weight"] = round(pos["eval_won"] / cu_value * 100, 4)
    return {"base_date": base_date, "cu_value_won": cu_value,
            "rows": len(rows), "opt_positions": positions}


def fetch_naver_pdf(ticker, today=None):
    import requests

    today = today or datetime.now(KST)
    res = requests.get(
        f"{NAVER_COMPONENT_API}/{ticker}/ETFComponent",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                               "AppleWebKit/537.36 Chrome/130 Safari/537.36",
                 "Referer": "https://stock.naver.com/"},
        timeout=25)
    res.raise_for_status()
    parsed = parse_naver_component(res.json())
    base = parsed["base_date"]
    if base:
        age = (today.date() - datetime.strptime(base, "%Y-%m-%d").date()).days
        if age > PDF_MAX_AGE_DAYS:
            raise ValueError(f"네이버 PDF 기준일이 {age}일 전으로 오래됨 ({base})")
    return parsed


def fetch_toplus(toplus_code):
    import requests

    res = requests.get(f"{TOPLUS}/{toplus_code}",
                       headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    res.raise_for_status()
    return parse_toplus_product(res.text)


def merge_with_previous(new_etfs, previous_payload):
    """실패 종목은 기존 값을 보존하고 stale 표시. 반환: (etfs, 실패 수)."""
    prev = {}
    if previous_payload and not previous_payload.get("is_sample"):
        prev = {e.get("ticker"): e for e in previous_payload.get("etfs", [])}
    failures = 0
    merged = []
    for e in new_etfs:
        if e.pop("_failed", False):
            failures += 1
            old = prev.get(e["ticker"])
            if old:
                kept = dict(old)
                kept["stale"] = True
                kept["stale_reason"] = e.get("stale_reason", "수집 실패")
                merged.append(kept)
            else:
                e["stale"] = True
                merged.append(e)
        else:
            e["stale"] = False
            merged.append(e)
    return merged, failures


# ---------------------------------------------------------------- 수집 (네트워크)
# m.stock.naver.com API. 해외 러너(GitHub Actions)에서는 차단될 수 있다.
M_STOCK = "https://m.stock.naver.com/api"
CHART_API = "https://api.stock.naver.com/chart/domestic"


def _get_json(url, timeout=10):
    import requests

    res = requests.get(url, headers=HEADERS, timeout=timeout)
    res.raise_for_status()
    return res.json()


def parse_market_value_eok(text):
    """'5조 176억' / '9,123억' -> 억원 float. 파싱 불가 시 None."""
    if not text:
        return None
    total = 0.0
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*조", str(text))
    if m:
        total += float(m.group(1).replace(",", "")) * 10_000
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*억", str(text))
    if m:
        total += float(m.group(1).replace(",", ""))
    return total if total > 0 else None


def parse_chart_rows(payload):
    """chart API priceInfos -> [{date, close}] 오름차순."""
    rows = []
    for info in (payload or {}).get("priceInfos", []):
        try:
            rows.append({
                "date": datetime.strptime(info["localDate"], "%Y%m%d"),
                "close": float(info["closePrice"]),
            })
        except (KeyError, TypeError, ValueError):
            continue
    uniq = {r["date"]: r for r in rows}
    return [uniq[d] for d in sorted(uniq)]


def fetch_chart_history(kind, code, foreign=False):
    """kind: 'item' | 'index'. 주봉(약 110주) — 12M/YTD 계산용.
    foreign=True면 chart/foreign/index/{code} (.INX, .NDX)."""
    end = datetime.now(KST)
    start = end - timedelta(days=800)
    base = "https://api.stock.naver.com/chart/foreign" if foreign else CHART_API
    url = (f"{base}/{kind}/{code}?periodType=weekCandle"
           f"&startDateTime={start:%Y%m%d}0000&endDateTime={end:%Y%m%d}2359")
    rows = parse_chart_rows(_get_json(url))
    if not rows:
        raise RuntimeError(f"차트 데이터 없음 ({kind}/{code})")
    return rows


def fetch_foreign_index_price(code):
    """해외 지수 현재값 (.INX, .NDX). api.stock.naver.com/index/{code}/basic"""
    d = _get_json(f"https://api.stock.naver.com/index/{code}/basic")
    return float(str(d["closePrice"]).replace(",", ""))


def fetch_usdkrw():
    """USD/KRW 환율. open.er-api.com (일 1회 갱신, 출처·시각 반환)."""
    d = _get_json("https://open.er-api.com/v6/latest/USD")
    rate = (d.get("rates") or {}).get("KRW")
    if not rate:
        raise RuntimeError("USD/KRW 환율 없음")
    return float(rate), d.get("time_last_update_utc")


def fetch_us_stock_price(symbol):
    """해외 개별주식 현재가(USD). 접미사 .O/.N/.K 순으로 시도."""
    for code in (symbol, symbol + ".O", symbol + ".N", symbol + ".K"):
        try:
            d = _get_json(f"https://api.stock.naver.com/stock/{code}/basic")
            return float(str(d["closePrice"]).replace(",", ""))
        except Exception:  # noqa: BLE001
            continue
    return None


def parse_etf_analysis(payload):
    """etfAnalysis 응답 -> 시가총액·총보수·연분배·현물비중. 없는 값은 None."""
    payload = payload or {}
    dividend = payload.get("dividend") or {}
    stock_ratio = None
    for item in payload.get("assetPortfolioList") or []:
        if item.get("detailTypeCode") == "EQUITY":
            stock_ratio = item.get("weight")
    return {
        "market_cap_eok": parse_market_value_eok(payload.get("marketValue")),
        "ter_pct": payload.get("totalFee"),
        "ann_div_rate": dividend.get("dividendYieldTtm"),
        "ann_div_amt": dividend.get("dividendPerShareTtm"),
        "is_annualized": False,  # TTM 실측 합산 기준
        "stock_ratio": stock_ratio,
        "listed_date": payload.get("listedDate"),
        "deviation_rate": payload.get("deviationRate"),
        "nav": payload.get("nav"),
        "base_index": payload.get("etfBaseIndex"),
    }


# 계약수를 못 가져오는 운용사의 사유 (2026-12-18 해외 IP 실측).
# (구) 운용사 직접 수집 차단 사유 — 네이버 PDF 통합 후 미사용, 기록용.
NO_CONTRACTS_REASON = {
    "미래에셋": "계약수 미제공 — 미래에셋 TIGER 사이트는 PDF 수량을 공개하나 해외 IP에서 403 차단 (KRX PDF는 로그인 필요)",
    "KB": "계약수 미제공 — KB RISE 사이트 해외 IP 접속 불가(타임아웃) (KRX PDF는 로그인 필요)",
    "신한": "계약수 미제공 — 신한 SOL 사이트 해외 IP 접속 불가 (KRX PDF는 로그인 필요)",
}


def fetch_etf(ticker, bm_rows, kospi200=None, toplus_code=None,
              samsung_fid=None, issuer=None, index_prices=None, fx_usdkrw=None):
    """종목 1개 수집. 분배·포지션은 to-plus, 계약수는 삼성 PDF, 나머지는 m.stock."""
    basic = _get_json(f"{M_STOCK}/stock/{ticker}/basic")
    close = str(basic.get("closePrice") or "").replace(",", "")
    if not close:
        raise RuntimeError("현재가 없음 (상장 여부·차단 확인 필요)")
    analysis = parse_etf_analysis(_get_json(f"{M_STOCK}/stock/{ticker}/etfAnalysis"))
    price_rows = fetch_chart_history("item", ticker)
    # 분배 이력이 없어 가격수익률(분배 제외)이다. 화면에도 그렇게 표기한다.
    returns = calc_period_returns(price_rows, [], bm_rows)
    result = {
        "_price_rows": price_rows,
        "now_price": int(float(close)),
        **analysis,
        "div_3m_items": [],
        "div_3m_sum_amt": None,
        "div_3m_sum_rate": None,
        "notional_ratio": None,
        "otm_pct": None,
        "notional_ratio_uncertain": True,
        "contracts": None,
        "opt_details": ["확인 필요"],
        "opt_positions": [],
        "prem_weight": None,
        "net_asset_eok": None,
        "returns": returns,
    }
    if toplus_code:
        try:
            tp = fetch_toplus(toplus_code)
            result["div_history"] = tp["div_history"]
            div_rows = []
            for d in tp["div_history"]:
                try:
                    div_rows.append({"date": datetime.strptime(d["base_date"], "%Y-%m-%d"),
                                     "div": d["amount"]})
                except (ValueError, KeyError):
                    continue
            if div_rows:
                result["returns"] = calc_period_returns(price_rows, div_rows, bm_rows)
            recent3 = tp["div_history"][:3]
            result["div_3m_items"] = [
                {"date": d["base_date"], "pay_date": d["pay_date"],
                 "amount": d["amount"], "rate": round(d["rate"], 2)}
                for d in recent3]
            if recent3:
                result["div_3m_sum_amt"] = sum(d["amount"] for d in recent3)
                result["div_3m_sum_rate"] = round(sum(d["rate"] for d in recent3), 2)
            positions = tp["opt_positions"]
            result.update({
                "opt_positions": positions,
                "prem_weight": (round(sum(p["premium_weight"] for p in positions), 2)
                                if positions else None),
                "net_asset_eok": tp["net_asset_eok"],
                "asset_composition": tp["asset_composition"],
                "opt_details": [
                    f"{p['name']} (프리미엄 비중 {p['premium_weight']}%, 계약수 미제공)"
                    for p in positions] or ["콜옵션 포지션 확인 안 됨"],
                "toplus": {"code": toplus_code,
                           "holdings_base_date": tp["holdings_base_date"],
                           "holdings_close_date": tp["holdings_close_date"],
                           "dist_base_date": tp.get("dist_base_date"),
                           "source": "to-plus.co.kr"},
            })
        except Exception as e:  # noqa: BLE001 - to-plus 실패는 종목 전체 실패 아님
            result["toplus_error"] = str(e)[:200]
            result["opt_details"] = ["to-plus 수집 실패 — 확인 필요"]
    # 명목 매도비중: 네이버 ETFComponent PDF(1CU) 계약수로 직접 계산.
    # 네이버가 막히면 삼성 3종목만 samsungfund.com PDF로 폴백한다.
    pdf = None
    pdf_source_name = None
    try:
        pdf = fetch_naver_pdf(ticker)
        pdf_source_name = "stock.naver.com ETFComponent"
    except Exception as e:  # noqa: BLE001
        result["pdf_error"] = f"네이버 PDF 수집 실패: {str(e)[:150]}"
        if samsung_fid:
            try:
                pdf = fetch_samsung_pdf(samsung_fid)
                pdf_source_name = "samsungfund.com"
                result.pop("pdf_error", None)
            except Exception as e2:  # noqa: BLE001
                result["pdf_error"] += f" / 삼성 PDF 폴백 실패: {str(e2)[:100]}"
    if pdf is not None:
        positions = pdf["opt_positions"]
        stock_prices = {}
        for pos in positions:
            under = pos.get("underlying")
            if under and under not in ("KOSPI200", "SP500", "NASDAQ100", "XSP"):
                price = fetch_us_stock_price(under)
                if price:
                    stock_prices[under] = price
        ratio, basis = calc_notional_ratio(
            positions, kospi200, pdf["cu_value_won"],
            denominator_basis=f"1CU PDF 평가금액 합계 ({pdf_source_name})",
            fx_usdkrw=fx_usdkrw, index_prices=index_prices,
            stock_prices=stock_prices)
        basis["pdf_base_date"] = pdf["base_date"]
        basis["pdf_rows"] = pdf["rows"]
        basis["source"] = pdf_source_name
        result.update({
            "otm_pct": calc_otm_pct(positions, kospi200, index_prices, stock_prices),
            "notional_ratio": ratio,
            "notional_ratio_uncertain": not all(
                p["multiplier_confirmed"] for p in positions) if positions else True,
            "notional_basis": basis,
            "contracts": (round(sum(abs(p["contracts"]) for p in positions), 2)
                          if positions else None),
            "contracts_basis": "1CU 기준 계약수 합계 (매도)",
            "opt_positions": positions,
            "prem_weight": (round(sum(p["premium_weight"] for p in positions), 2)
                            if positions else None),
            "opt_details": [
                f"{p['name']} (계약수 {p['contracts']}/CU, "
                f"프리미엄 비중 {round(p['premium_weight'], 2)}%)"
                for p in positions] or ["콜옵션 포지션 확인 안 됨"],
            "pdf_source": {"source": pdf_source_name,
                           "base_date": pdf["base_date"],
                           "cu_value_won": round(pdf["cu_value_won"]),
                           "rows": pdf["rows"]},
        })
    else:
        result["notional_basis"] = {
            "missing": result.get("pdf_error", "PDF 계약수 수집 실패"),
            "positions": result.get("opt_positions", [])}
    return result


def load_json(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return None


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    now = datetime.now(KST)
    today_str = now.strftime("%Y-%m-%d")
    previous = load_json(LATEST_PATH)

    bm_by_key, index_prices = {}, {}
    kospi200 = None
    try:
        bm_by_key["KOSPI200"] = fetch_chart_history("index", "KPI200")
        kospi200 = round(float(str(
            _get_json(f"{M_STOCK}/index/KPI200/basic").get("closePrice", "")
        ).replace(",", "")), 2)
        index_prices["KOSPI200"] = kospi200
    except Exception as e:  # noqa: BLE001
        print(f"KOSPI200 수집 실패: {e}", file=sys.stderr)
        bm_by_key["KOSPI200"] = []
    for key in ("SP500", "NASDAQ100"):
        spec = BENCHMARKS[key]
        try:
            bm_by_key[key] = fetch_chart_history("index", spec["code"], foreign=True)
            index_prices[key] = fetch_foreign_index_price(spec["code"])
        except Exception as e:  # noqa: BLE001
            print(f"{key} 수집 실패: {e}", file=sys.stderr)
            bm_by_key[key] = []
    fx_usdkrw, fx_asof = None, None
    try:
        fx_usdkrw, fx_asof = fetch_usdkrw()
    except Exception as e:  # noqa: BLE001
        print(f"환율 수집 실패: {e}", file=sys.stderr)

    etfs = []
    for item in MASTER:
        base = dict(item)
        try:
            if kospi200 is None:
                raise RuntimeError("KOSPI200 값 없음")
            base.update(fetch_etf(item["ticker"], bm_by_key[item["benchmark_key"]],
                                  kospi200, item.get("toplus_code"),
                                  samsung_fid=item.get("samsung_fid"),
                                  issuer=item.get("issuer"),
                                  index_prices=index_prices, fx_usdkrw=fx_usdkrw))
            base["benchmark_label"] = BENCHMARKS[item["benchmark_key"]]["label"]
            base["alpha_is_reference"] = bool(item.get("alpha_reference")) or (
                item["benchmark_key"] == "KOSPI200" and item["benchmark"] != "KOSPI200")
        except Exception as e:  # noqa: BLE001
            print(f"{item['ticker']} 수집 실패: {e}", file=sys.stderr)
            base["_failed"] = True
            base["stale_reason"] = str(e)[:200]
        etfs.append(base)

    # 누적 수익률 차트용 주봉 시계열 (최근 65주, 날짜 정렬)
    all_dates = sorted({r["date"] for e in etfs for r in e.get("_price_rows", [])}
                       | {r["date"] for rows in bm_by_key.values() for r in rows})[-65:]
    def _align(rows):
        m = {r["date"]: r["close"] for r in rows}
        return [m.get(d) for d in all_dates]
    series = {
        "dates": [d.strftime("%Y-%m-%d") for d in all_dates],
        "etfs": {e["ticker"]: _align(e.get("_price_rows", [])) for e in etfs},
        "benchmarks": {k: _align(rows) for k, rows in bm_by_key.items()},
        "basis": "주봉 종가, 분배 제외 가격수익률",
    }
    for e in etfs:
        e.pop("_price_rows", None)
        e.pop("div_history", None)  # TR 계산에만 쓰고 파일에는 남기지 않음
    etfs, failures = merge_with_previous(etfs, previous)
    etfs, excluded = filter_by_market_cap(etfs)
    prev_by_ticker = {}
    if previous and not previous.get("is_sample"):
        prev_by_ticker = {e.get("ticker"): e for e in previous.get("etfs", [])}
    for e in etfs:
        if not e.get("notional_ratio"):
            old = prev_by_ticker.get(e["ticker"]) or {}
            if old.get("notional_ratio"):
                e["prev_notional_ratio"] = old["notional_ratio"]
                e["prev_notional_date"] = previous.get("date")
    if excluded:
        print("시총 기준 제외:", ", ".join(
            f"{x['ticker']} {x['name']} {x['market_cap_eok']:,.0f}억" for x in excluded))
    # series도 최종 종목만 남긴다
    keep_tickers = {e["ticker"] for e in etfs}
    series["etfs"] = {k: v for k, v in series["etfs"].items() if k in keep_tickers}
    payload = {
        "excluded": excluded,
        "min_market_cap_eok": MIN_MARKET_CAP_EOK,
        "series": series,
        "updated_at": now.strftime("%Y-%m-%d %H:%M KST"),
        "date": today_str,
        "kospi200": kospi200,
        "index_prices": index_prices,
        "fx_usdkrw": fx_usdkrw,
        "fx_asof": fx_asof,
        "fx_source": "open.er-api.com",
        "is_sample": False,
        "etfs": etfs,
    }
    # 전 종목 실패면 기존 파일을 덮지 않는다
    if failures < len(MASTER):
        with open(LATEST_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        history = load_json(HISTORY_PATH) or {"dates": [], "series": {}}
        ratios = {e["ticker"]: e.get("notional_ratio") for e in etfs if not e.get("stale")}
        names = {e["ticker"]: e["name"] for e in etfs}
        history = update_history(history, today_str, ratios, names)
        history["series"] = {k: v for k, v in history["series"].items()
                             if k in keep_tickers}
        with open(HISTORY_PATH, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    print(f"성공 {len(MASTER) - failures} / 실패 {failures}")
    return 1 if failures == len(MASTER) else 0


if __name__ == "__main__":
    sys.exit(main())
