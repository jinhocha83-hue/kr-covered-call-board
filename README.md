# 국내 커버드콜 ETF 9선 트래킹 보드 (신규)

국내 주식형 커버드콜 ETF 9종목의 연분배율(TTM), 시가총액, 총보수,
기간별 가격수익률(분배 제외)과 KOSPI 200 대비
초과수익률(Alpha)을 GitHub Pages + GitHub Actions로 매일 평일 16:10 KST에
자동 수집·갱신하는 정적 보드입니다. 기존 covered-call-board와 별개의
신규 리포지토리용 패키지입니다.

## 구성

```
.github/workflows/update_board.yml  # 평일 16:10 KST 자동 수집·커밋
scripts/fetch_covered_call.py       # 수집·계산 엔진
index.html                          # 대시보드 (Chart.js, 반응형)
data/latest.json                    # 최신 스냅샷 (실데이터)
data/history.json                   # 일별 매도비중 누적 (최근 90영업일)
tests/test_fetch_covered_call.py    # 오프라인 단위 테스트
```

## 배포 순서

1. GitHub에 새 **public** 리포지토리를 만들고 이 폴더 전체를 업로드합니다.
2. Settings → Pages → Source: `Deploy from a branch`, Branch: `main` / `/ (root)`.
3. Settings → Actions → General → Workflow permissions: **Read and write permissions**.
4. Actions 탭 → `Update Domestic Covered Call ETF Board` → **Run workflow**로 첫 수집 실행.
5. 이후 평일 16:10 KST마다 자동 갱신됩니다.

## 데이터 원칙과 주의사항

- **수집 경로 (2026-12-18 교체)**: 네이버 금융 구 엔드포인트
  (`finance.naver.com`)가 410/404로 사망해 m.stock.naver.com API로
  교체했습니다. 현재가 `api/stock/{code}/basic`, 시가총액·총보수·
  연분배율(TTM)·현물비중 `api/stock/{code}/etfAnalysis`, 기간별 수익률과
  KOSPI 200은 `api.stock.naver.com/chart/domestic/{item|index}/{code}` 주봉
  (일봉은 약 110거래일만 제공)입니다.
- **to-plus.co.kr 통합 (2026-12-18)**: 한국투자신탁운용 투자플러스 TO+ 상품
  페이지에서 최근 3개월 분배 이력(기준일·지급일·주당 분배금·분배율),
  콜옵션 매도 포지션(종목명·만기·행사가·프리미엄 비중), 자산구성,
  순자산 총액을 가져옵니다. 출처와 기준일은 데이터의 `toplus` 필드에 남깁니다.
  로그인 없이 공개 페이지에서 확인했습니다.
- **못 가져오는 항목 (확인 필요)**: 콜옵션 매도 계약수. to-plus 구성종목은
  종목명과 비중(%)만 제공하고 수량·계약수가 없어, 명목 매도비중
  (계약수 x 승수 x 기초가격 / 순자산)을 계산할 수 없습니다. 계산 함수
  (`calc_notional_ratio`)와 근거 필드(`notional_basis`: 승수·기초가격·분모·
  부족 항목)는 갖춰 뒀고, 계약수를 주는 PDF 출처가 생기면 바로 계산됩니다.
  승수는 미니 코스피200 위클리 50,000원, 코스피200 250,000원으로 확정,
  개별주식 옵션은 10주 가정(미확정)입니다. 현재 9종목 포지션은 전부
  지수옵션이라 개별주식 승수 가정은 쓰이지 않습니다.
- **이용약관 주의**: to-plus 약관은 사전 승낙 없이 서비스 정보를 복제·유통
  하거나 데이터베이스화하는 것을 금지합니다. 개인 확인용을 넘어 공개
  배포(GitHub Pages)할 경우 한국투자신탁운용 승인 여부를 확인해야 합니다.
  robots.txt는 `/api/`만 차단하고 상품 페이지는 허용합니다.
- **샘플 데이터**: `is_sample: true`인 파일은 화면 확인용 샘플이며 배너가
  뜹니다. 수집 성공 시 실데이터로 교체되고, 샘플 수치는 보존 대상에서
  제외됩니다.
- **수집 실패 시**: 기존 값을 보존하고 `stale`로 표시합니다. 실패 종목을
  추정값으로 채우지 않습니다. 전 종목 실패면 종료 코드 1이며 기존 파일을
  덮지 않습니다. 워크플로우 수집 단계는 `continue-on-error`라 실패 알림
  메일이 매일 오지 않고, 실행 화면에 경고만 남습니다. 테스트 실패는
  워크플로우 실패로 남습니다.
- **시가총액 ≠ 순자산**: 화면의 금액은 네이버 금융 시가총액입니다.
  순자산(AUM)과 다르므로 그렇게 표기했습니다.
- **총보수**: 파싱 실패 시 0이 아니라 `null`로 두고 화면에 `-`로 표시합니다.
- **Alpha 참고 비교**: 기초지수가 KOSPI 200이 아닌 종목(반도체TOP10,
  금융고배당TOP10, 배당커버드콜, 코리아밸류업 등)의 Alpha는 참고 비교이며
  화면에 †로 표시했습니다.
- **개별주식 옵션 승수 가정**: KOSPI200 옵션 250,000원, 미니 50,000원은
  표준 규격이지만, 개별주식 옵션 승수는 코드에서 10주로 **가정**했습니다
  (`SINGLE_STOCK_OPTION_MULTIPLIER`). 확인되지 않은 가정이므로 해당 종목은
  화면에 `?`를 붙여 단정하지 않습니다. KRX 상품 규격으로 확인한 뒤
  종목별로 교체해야 합니다.
- **종목코드**: 498400, 472150, 0219E0, 498410, 475720, 0177R0, 0094M0,
  0167B0, 0262B0 — 2026-12-18 m.stock API 조회로 9개 전부 상장·조회
  가능함을 확인했습니다.
- **해외 러너 차단 가능성**: m.stock.naver.com API도 GitHub Actions 해외
  IP에서 차단될 수 있습니다. 그 경우 자동 수집은 계속 실패(경고)하고
  데이터는 보존됩니다. 한국 IP 수집 경로가 필요할 수 있습니다.
- 수익률은 분배금을 제외한 가격수익률(주봉 종가 기준)입니다. 분배 이력이
  없어 TR로 보정하지 않으며 화면에도 그렇게 표기했습니다.

## 로컬 실행

```bash
pip install requests pytest
python -m pytest -q
python scripts/fetch_covered_call.py
python -m http.server 8000   # http://localhost:8000
```
