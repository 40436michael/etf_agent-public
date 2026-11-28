"""The TX near-month after-hours (night) session, 15:00–05:00.

The morning runs read TAIFEX's real-time quote site (mis.taifex.com.tw): its after-hours rows carry the last trade,
the reference (the day session's settlement), the day session the night follows (CDate) and the last trade's time.

The daily report OpenAPI (parse_txf_csv) books a night session under the NEXT trading day, and the report for day T
only exists after T's day session, so at 05:30 on T it cannot hold the night that has just ended. The endpoint has
answered both as CSV with Chinese headers (BOM) and as JSON with English keys.
"""
import csv
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from agent.ingest.http import http_post_json
from agent.ingest.parsing import num
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE, now_tpe

FUT_URL = "https://openapi.taifex.com.tw/v1/DailyMarketReportFut"
MIS_URL = "https://mis.taifex.com.tw/futures/api/getQuoteList"
MIS_QUERY = {"MarketType": "1", "SymbolType": "F", "KindID": "1", "CID": "TXF", "ExpireMonth": "", "RowSize": "全部",
             "PageNo": "", "SortColumn": "", "AscDesc": "A"}       # MarketType 1 = after-hours session
MONTHS = "ABCDEFGHIJKL"                                           # TAIFEX contract month codes, January first
CLOSED = ("040000", "050100")                                    # a last trade in this window: the night is over


@dataclass(frozen=True)
class FuturesNight:
    day: date              # the trading day the night session belongs to
    day_close: float       # previous day's reference (night close − night change)
    night_close: float
    gap_pct: float


JSON_KEYS = {"Date": "日期", "Contract": "契約代號", "ContractMonth(Week)": "到期月份(週別)", "Last": "最後成交價",
             "Change": "漲跌價", "TradingSession": "交易時段"}


def parse_txf_csv(body: bytes, day: date) -> FuturesNight | None:
    text = body.decode("utf-8-sig")
    if text.lstrip().startswith("["):
        rows = [{JSON_KEYS.get(k, k): v for k, v in r.items()} for r in json.loads(text)]
    else:
        rows = list(csv.DictReader(io.StringIO(text)))
    night = [r for r in rows if r["契約代號"] == "TX" and r["交易時段"] == "盤後" and r["日期"] == f"{day:%Y%m%d}"
             and re.fullmatch(r"\d{6}", r["到期月份(週別)"].strip())]
    if not night:
        return None
    r = min(night, key=lambda r: r["到期月份(週別)"])          # near month
    close, change = num(r["最後成交價"]), num(r["漲跌價"])
    if close is None or change is None:
        return None
    prev = close - change
    return FuturesNight(day, prev, close, close / prev - 1)


def _expiry(symbol: str, near: date) -> tuple[int, int]:
    year = near.year - near.year % 10 + int(symbol[4])
    return (year + 10 if year < near.year - 1 else year), MONTHS.index(symbol[3]) + 1


def parse_mis_night(body: bytes, trade_date: date, asof: date) -> FuturesNight | None:
    """The near-month TX night session that followed `asof`'s day session and has closed: the night belonging to
    `trade_date`. None while it is still trading (the evening run), when the latest night follows an earlier day,
    or when a weekday without trading (a typhoon closure, a holiday) lies between: US sessions ran since that night."""
    if any((asof + timedelta(days=k)).weekday() < 5 for k in range(1, (trade_date - asof).days)):
        return None
    rows = [r for r in (json.loads(body).get("RtData") or {}).get("QuoteList") or []
            if re.fullmatch(r"TXF[A-L]\d-M", str(r.get("SymbolID", ""))) and r.get("CDate") == f"{asof:%Y%m%d}"]
    if not rows:
        return None
    r = min(rows, key=lambda r: _expiry(r["SymbolID"], asof))
    last, ref, t = num(r.get("CLastPrice")), num(r.get("CRefPrice")), str(r.get("CTime") or "")
    if not last or not ref or not CLOSED[0] <= t <= CLOSED[1]:
        return None
    return FuturesNight(trade_date, ref, last, last / ref - 1)


def fetch_txf(day: date, store: Path, asof: date | None = None) -> tuple[FuturesNight | None, list[Snapshot]]:
    body = http_post_json(MIS_URL, MIS_QUERY)
    night = parse_mis_night(body, day, asof) if asof else None
    snap = save_snapshot(store, f"taifex.mis_quotes.{day:%Y%m%d}", MIS_URL, "taifex",
                         datetime.combine(day, time(5, 0), TPE) if night else now_tpe(), body)
    return night, [snap]
