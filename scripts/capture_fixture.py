"""Capture small, real response samples as test fixtures (stdlib only, so it runs before agent code exists).

Usage: python scripts/capture_fixture.py quotes
Each capture keeps only a few rows; check one value against the exchange website by hand.
"""
import json
import ssl
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
CTX = ssl.create_default_context()
CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT


def get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        return json.loads(r.read())


def quotes() -> None:
    out = ROOT / "tests" / "fixtures" / "quotes"
    out.mkdir(parents=True, exist_ok=True)
    twse = get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
    keep = [r for r in twse if r["Code"] in ("2330", "2317", "3711")]
    no_close = next((r for r in twse if not r["ClosingPrice"].replace(".", "").strip().isdigit()), None)
    if no_close is None:   # no untraded row today: add a marked synthetic one to exercise the parser
        no_close = dict(keep[0], Code="9999", Name="合成列：無成交", ClosingPrice="", TradeVolume="0", TradeValue="0")
    keep.append(no_close)
    (out / "twse_stock_day_all.json").write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
    tpex = get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")
    keep = [r for r in tpex if r["SecuritiesCompanyCode"] in ("5274", "3529")]
    (out / "tpex_daily_close.json").write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
    print("twse rows:", [r["Code"] for r in json.loads((out / "twse_stock_day_all.json").read_text(encoding="utf-8"))])
    print("tpex rows:", [r["SecuritiesCompanyCode"] for r in keep])


def _rows(d: dict, codes: tuple[str, ...], col: int = 0) -> dict:
    return dict(d, data=[r for r in d["data"] if str(r[col]).strip() in codes])


def official() -> None:
    """Institutional flows, market summary, valuation and ex-rights for 2026-10-22 (Task 9)."""
    import time
    out = ROOT / "tests" / "fixtures" / "official"
    out.mkdir(parents=True, exist_ok=True)
    tw = "https://www.twse.com.tw/rwd/zh"
    tp = "https://www.tpex.org.tw"

    def save(name, obj):
        (out / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(3.2)

    save("t86_20261022.json", _rows(get_json(f"{tw}/fund/T86?date=20261022&selectType=ALLBUT0999&response=json"),
                                    ("2330", "2317", "3711")))
    d = get_json(f"{tp}/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date=2026/10/22&response=json")
    d["tables"] = [dict(t, data=[r for r in t.get("data", []) if r[0] in ("5274", "3529")]) for t in d["tables"]]
    save("tpex_insti_20261022.json", d)
    save("mi_index_ms_20261022.json", get_json(f"{tw}/afterTrading/MI_INDEX?date=20261022&type=MS&response=json"))
    save("bfi82u_20261022.json", get_json(f"{tw}/fund/BFI82U?type=day&dayDate=20261022&response=json"))
    save("fmtqik_202610.json", get_json(f"{tw}/afterTrading/FMTQIK?date=20261001&response=json"))
    save("bwibbu_20261022.json", _rows(get_json(f"{tw}/afterTrading/BWIBBU_d?date=20261022&selectType=ALL&response=json"),
                                       ("2330", "2317", "6669")))
    d = get_json(f"{tp}/www/zh-tw/afterTrading/peQryDate?date=2026/10/22&response=json")
    d["tables"] = [dict(t, data=[r for r in t.get("data", []) if r[0].strip() in ("5274", "3529")]) for t in d["tables"]]
    save("tpex_pe_20261022.json", d)
    d = get_json(f"{tw}/exRight/TWT49U?startDate=20250101&endDate=20261022&response=json")
    kinds = {}
    for r in d["data"]:
        kinds.setdefault(r[6], r)
    d["data"] = list(kinds.values()) + [r for r in d["data"] if r[1] == "2330"][-2:]
    save("twt49u_sample.json", d)
    save("tpex_exright_daily.json", get_json(f"{tp}/openapi/v1/tpex_exright_daily"))
    save("tpex_index.json", get_json(f"{tp}/openapi/v1/tpex_index"))
    print("saved", sorted(p.name for p in out.iterdir()))


def vendor() -> None:
    """Yahoo chart (2330.TW, 2026-10-15..10-22) and cnyes OTC index history, trimmed (Tasks 10 and 12)."""
    import datetime as dt
    out = ROOT / "tests" / "fixtures" / "vendor"
    out.mkdir(parents=True, exist_ok=True)
    tz = dt.timezone(dt.timedelta(hours=8))
    p1 = int(dt.datetime(2026, 10, 15, tzinfo=tz).timestamp())
    p2 = int(dt.datetime(2026, 10, 22, 23, 59, tzinfo=tz).timestamp())
    y = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/2330.TW?period1={p1}&period2={p2}"
                 "&interval=1d&events=div%2Csplit&includeAdjustedClose=true")
    (out / "yahoo_2330_TW.json").write_text(json.dumps(y, ensure_ascii=False), encoding="utf-8")
    c = get_json(f"https://ws.api.cnyes.com/ws/api/v1/charting/history?resolution=D&symbol=TWS:OTC01:INDEX&from={p2}&to={p1}")
    (out / "cnyes_OTC01.json").write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    print("yahoo bars:", len(y["chart"]["result"][0]["timestamp"]), "cnyes bars:", len(c["data"]["t"]))


def revenue() -> None:
    """MOPS monthly revenue summary for 2026-09 (ROC 115), four pages, a few rows each, kept in cp950 (Task 11)."""
    import re
    import time
    out = ROOT / "tests" / "fixtures" / "revenue"
    out.mkdir(parents=True, exist_ok=True)
    keep = {("sii", 0): ("2330", "2317", "2881"), ("sii", 1): ("3661",), ("otc", 0): ("5274",), ("otc", 1): ("4966",)}
    for (mkt, foreign), codes in keep.items():
        req = urllib.request.Request(f"https://mopsov.twse.com.tw/nas/t21/{mkt}/t21sc03_115_9_{foreign}.html",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
            text = r.read().decode("cp950", errors="replace")
        rows = [m.group(0) for m in re.finditer(r"<tr align=right><td align=center>(\d{4})</td>.*?</tr>", text, re.I | re.S)
                if m.group(1) in codes]
        page = ("<html><head><meta http-equiv='Content-Type' content='text/html;charset=big5'></head><body><table>"
                + "".join(rows) + "</table></body></html>")
        (out / f"{mkt}_{foreign}_115_9.html").write_bytes(page.encode("cp950", errors="replace"))
        print(mkt, foreign, len(rows), "rows")
        time.sleep(3.2)


def intl() -> None:
    """TAIFEX daily futures CSV (TX rows only) and a Yahoo ^SOX chart (Task 12)."""
    out = ROOT / "tests" / "fixtures" / "intl"
    out.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request("https://openapi.taifex.com.tw/v1/DailyMarketReportFut", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        lines = r.read().decode("utf-8-sig").splitlines()
    keep = [lines[0]] + [ln for ln in lines[1:] if ln.split(",")[1] == "TX"]
    (out / "taifex_fut.csv").write_text("﻿" + "\n".join(keep) + "\n", encoding="utf-8")
    sox = get_json("https://query1.finance.yahoo.com/v8/finance/chart/%5ESOX?range=10d&interval=1d")
    (out / "yahoo_SOX.json").write_text(json.dumps(sox), encoding="utf-8")
    print("taifex TX rows:", len(keep) - 1, "sox bars:", len(sox["chart"]["result"][0]["timestamp"]))


if __name__ == "__main__":
    {"quotes": quotes, "official": official, "vendor": vendor, "revenue": revenue, "intl": intl}[sys.argv[1]]()
