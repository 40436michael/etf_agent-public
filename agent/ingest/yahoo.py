"""Yahoo chart API (vendor): daily close, split- and dividend-adjusted close, volume."""
import json
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from urllib.parse import quote

from agent.ingest.http import http_get
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE, now_tpe

CHART_URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1={p1}&period2={p2}"
             "&interval=1d&events=div%2Csplit&includeAdjustedClose=true")


@dataclass(frozen=True)
class YahooSeries:
    symbol: str
    dates: list[date]
    close: list[float]
    adj: list[float]
    volume: list[int]


def parse_yahoo_chart(body: bytes) -> YahooSeries:
    res = (json.loads(body).get("chart", {}).get("result") or [None])[0]
    if not res:
        return YahooSeries("", [], [], [], [])
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    dates, close, adjc, vol, seen = [], [], [], [], set()
    for i, t in enumerate(res.get("timestamp") or []):
        if q["close"][i] is None or adj[i] is None:
            continue
        d = datetime.fromtimestamp(t, TPE).date()
        if d in seen:
            continue
        seen.add(d)
        dates.append(d)
        close.append(float(q["close"][i]))
        adjc.append(float(adj[i]))
        vol.append(int(q["volume"][i] or 0))
    return YahooSeries(res.get("meta", {}).get("symbol", ""), dates, close, adjc, vol)


def fetch_yahoo_chart(symbol: str, start: date, end: date, store: Path, key: str | None = None
                      ) -> tuple[YahooSeries, Snapshot]:
    p1 = int(datetime.combine(start, time(0, 0), TPE).timestamp())
    p2 = int(datetime.combine(end, time(23, 59), TPE).timestamp())
    url = CHART_URL.format(sym=quote(symbol), p1=p1, p2=p2)
    body = http_get(url, min_interval=0.8)
    snap = save_snapshot(store, key or f"vendor.yahoo.{symbol}", url, "vendor", content_time(body, now_tpe()), body)
    return parse_yahoo_chart(body), snap


def content_time(body: bytes, fetched: datetime) -> datetime:
    """The last trade Yahoo reports (else the last bar's start), never later than the fetch: the query's end date says
    nothing about when the prices are from."""
    try:
        res = json.loads(body)["chart"]["result"][0]
        t = res.get("meta", {}).get("regularMarketTime") or (res.get("timestamp") or [None])[-1]
    except (ValueError, KeyError, IndexError, TypeError):
        t = None
    return min(datetime.fromtimestamp(t, TPE), fetched) if t else fetched
