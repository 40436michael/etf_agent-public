"""cnyes charting API (vendor): daily closes for symbols Yahoo lacks (TPEx index OTC01, delisted 5371)."""
import json
from datetime import date, datetime, time
from pathlib import Path

from agent.ingest.http import http_get
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

HISTORY_URL = "https://ws.api.cnyes.com/ws/api/v1/charting/history?resolution=D&symbol={sym}&from={p2}&to={p1}"


def parse_cnyes_history(body: bytes) -> dict[date, float]:
    d = json.loads(body)["data"]
    return {datetime.fromtimestamp(t, TPE).date(): float(c) for t, c in zip(d["t"], d["c"]) if c is not None}


def fetch_cnyes_history(symbol: str, start: date, end: date, store: Path) -> tuple[dict[date, float], Snapshot]:
    p1 = int(datetime.combine(start, time(0, 0), TPE).timestamp())
    p2 = int(datetime.combine(end, time(23, 59), TPE).timestamp())
    url = HISTORY_URL.format(sym=symbol, p1=p1, p2=p2)
    body = http_get(url, min_interval=1.0)
    snap = save_snapshot(store, f"vendor.cnyes.{symbol.replace(':', '_')}", url, "vendor",
                         datetime.combine(end, time(14, 30), TPE), body)
    return parse_cnyes_history(body), snap
