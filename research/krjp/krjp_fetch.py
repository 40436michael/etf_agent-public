"""Fetch 2y daily series from Yahoo for KR/JP candidates, TW sub-theme members and US peers; probe backup sources.
From the repo root: PYTHONPATH=. .venv/Scripts/python research/krjp/krjp_fetch.py OUT_DIR"""
import csv
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

from agent.ingest.http import UA
from agent.ingest.yahoo import fetch_yahoo_chart

out = Path(sys.argv[1])
store = out / "yahoo_store"
store.mkdir(parents=True, exist_ok=True)

KR = ["^KS11", "^KQ11", "005930.KS", "000660.KS", "009150.KS", "042700.KS", "267260.KS", "010120.KS", "298040.KS",
      "007660.KS", "011070.KS", "058470.KQ", "095340.KQ", "KRW=X"]
JP = ["^N225", "1306.T", "8035.T", "6857.T", "6146.T", "6920.T", "7735.T", "4063.T", "3436.T", "4062.T", "3110.T",
      "5803.T", "5801.T", "5802.T", "6981.T", "285A.T", "9984.T", "6526.T", "6501.T", "4004.T", "2802.T", "5706.T",
      "JPY=X", "NIY=F", "NKD=F", "^TOPX"]
US = ["^SOX", "^IXIC", "TSM", "NVDA", "AMD", "AVGO", "MU", "DELL", "SMCI", "VRT", "ANET"]
GROUPS = {"記憶體", "測試介面與設備", "PCB/CCL/載板", "網通與光通訊", "散熱與電源", "被動元件"}
EXTRA_TW = {"2330", "3711", "2449", "6488", "5483", "6182", "3443", "3661"}
tw, members = ["^TWII"], {}
for r in csv.DictReader(open("data/universe.csv", encoding="utf-8-sig")):
    if r["theme_group"] in GROUPS or r["code"] in EXTRA_TW:
        sym = f"{r['code']}.{'TW' if r['market'] == 'twse' else 'TWO'}"
        tw.append(sym)
        members[sym] = (r["theme_group"], r["name"], r["sub_industry"])

series, report = {}, []
for sym in KR + JP + US + tw:
    try:
        s, _ = fetch_yahoo_chart(sym, date(2024, 10, 20), date(2026, 10, 25), store,
                                 key=f"probe.{sym.replace('^', '').replace('=', '_')}")
    except Exception as e:                       # noqa: BLE001 - a probe reports every failure
        report.append(f"FAIL {sym}: {type(e).__name__} {e}"[:200])
        continue
    if not s.dates:
        report.append(f"EMPTY {sym}")
        continue
    series[sym] = {"dates": [d.isoformat() for d in s.dates], "adj": s.adj, "close": s.close, "volume": s.volume}
    report.append(f"OK {sym:<10} bars={len(s.dates):4d} first={s.dates[0]} last={s.dates[-1]} close={s.close[-1]:.2f}")

json.dump({"series": series, "members": members}, open(out / "krjp_series.json", "w", encoding="utf-8"))

PROBES = {
    "naver_kospi": "https://m.stock.naver.com/api/index/KOSPI/basic",
    "naver_skhynix": "https://m.stock.naver.com/api/stock/000660/basic",
    "naver_kospi200_fut": "https://m.stock.naver.com/api/index/FUT/basic",
    "krx_data_portal": "https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201020101",
    "nikkei_daily_csv": "https://indexes.nikkei.co.jp/nkave/historical/nikkei_stock_average_daily_en.csv",
    "stooq_nikkei": "https://stooq.com/q/d/l/?s=^nkx&i=d",
    "jquants_api": "https://api.jquants.com/v1/markets/trading_calendar",
}
for name, url in PROBES.items():
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read(400)
            report.append(f"PROBE {name}: HTTP {resp.status} {resp.headers.get('Content-Type')} | "
                          f"{body[:160]!r}")
    except Exception as e:                       # noqa: BLE001
        report.append(f"PROBE {name}: {type(e).__name__} {str(e)[:150]}")

(out / "krjp_fetch_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
print(f"series={len(series)} lines={len(report)}")
