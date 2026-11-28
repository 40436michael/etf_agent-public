"""Market-level daily data (TAIEX, breadth, foreign net value, OTC index) and P/E ratios."""
import json
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

from agent.ingest.cnyes import fetch_cnyes_history
from agent.ingest.http import http_get
from agent.ingest.parsing import NoData, for_day, num, tw_date, twse_ok
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

TW = "https://www.twse.com.tw/rwd/zh"
FMTQIK_URL = TW + "/afterTrading/FMTQIK?date={d:%Y%m}01&response=json"
MI_INDEX_URL = TW + "/afterTrading/MI_INDEX?date={d:%Y%m%d}&type=MS&response=json"
BFI82U_URL = TW + "/fund/BFI82U?type=day&dayDate={d:%Y%m%d}&response=json"
TPEX_INDEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_index"
OTC_CNYES = "TWS:OTC01:INDEX"
BWIBBU_URL = TW + "/afterTrading/BWIBBU_d?date={d:%Y%m%d}&selectType=ALL&response=json"
TPEX_PE_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/peQryDate?date={d:%Y/%m/%d}&response=json"
FOREIGN_ROW = "外資及陸資(不含外資自營商)"


@dataclass(frozen=True)
class MarketDay:
    day: date
    taiex_close: float
    taiex_chg_pct: float
    up_count: int
    down_count: int
    foreign_net_value: float      # NTD, TWSE foreign and mainland investors excluding dealers
    otc_close: float | None


def parse_fmtqik(body: bytes) -> dict[date, tuple[float, float]]:
    """TAIEX close and point change for every trading day of the month."""
    d = twse_ok(json.loads(body))
    return {tw_date(r[0]): (num(r[4]), num(r[5])) for r in d["data"]}


def parse_mi_index_breadth(body: bytes) -> tuple[int, int]:
    """Listed stocks up and down (the 股票 column of 漲跌證券數合計; limit moves in brackets)."""
    d = twse_ok(json.loads(body))
    table = next((t for t in d.get("tables", []) if t.get("title") == "漲跌證券數合計"), None)
    if not table:
        raise NoData("MI_INDEX has no breadth table")
    rows = {r[0][:2]: int(num(r[2].split("(")[0]) or 0) for r in table["data"]}
    return rows["上漲"], rows["下跌"]


def parse_bfi82u_foreign(body: bytes) -> float:
    d = twse_ok(json.loads(body))
    return next(num(r[3]) for r in d["data"] if r[0].strip() == FOREIGN_ROW)


def parse_tpex_index(body: bytes) -> dict[date, float]:
    return {tw_date(r["Date"]): num(r["Close"]) for r in json.loads(body)}


def build_market_day(day: date, fmtqik: bytes, mi_index: bytes, bfi82u: bytes, tpex_index: bytes | None) -> MarketDay:
    closes = parse_fmtqik(fmtqik)
    if day not in closes:
        raise NoData(f"FMTQIK has no row for {day}")
    close, change = closes[day]
    for body, what in ((mi_index, "MI_INDEX"), (bfi82u, "BFI82U")):
        for_day(twse_ok(json.loads(body)), day, what)
    up, down = parse_mi_index_breadth(mi_index)
    otc = parse_tpex_index(tpex_index).get(day) if tpex_index else None
    return MarketDay(day, close, change / (close - change), up, down, parse_bfi82u_foreign(bfi82u), otc)


def fetch_market_day(day: date, store: Path) -> tuple[MarketDay, list[Snapshot]]:
    as_of = datetime.combine(day, time(18, 30), TPE)
    snaps, bodies = [], {}
    for key, url, auth in ((f"twse.fmtqik.{day:%Y%m}", FMTQIK_URL.format(d=day), "twse"),
                           (f"twse.mi_index.{day:%Y%m%d}", MI_INDEX_URL.format(d=day), "twse"),
                           (f"twse.bfi82u.{day:%Y%m%d}", BFI82U_URL.format(d=day), "twse"),
                           ("tpex.index", TPEX_INDEX_URL, "tpex")):
        bodies[key.split(".")[1]] = body = http_get(url, min_interval=3.2)
        snaps.append(save_snapshot(store, key, url, auth, as_of, body))
    m = build_market_day(day, bodies["fmtqik"], bodies["mi_index"], bodies["bfi82u"], bodies["index"])
    if m.otc_close is None:          # the TPEx file is sometimes `[]` in the evening (11/1); cnyes OTC01 has the close
        try:
            otc, snap = fetch_cnyes_history(OTC_CNYES, day - timedelta(days=10), day, store)
        except Exception:
            return m, snaps
        if day in otc:
            m = replace(m, otc_close=otc[day])
            snaps.append(snap)
    return m, snaps


def parse_twse_bwibbu(body: bytes) -> dict[str, float | None]:
    d = twse_ok(json.loads(body))
    return {r[0].strip(): num(r[5]) for r in d["data"]}


def parse_tpex_pe(body: bytes) -> dict[str, float | None]:
    d = json.loads(body)
    rows = next((t["data"] for t in d.get("tables", []) if t.get("data")), None)
    if not rows:
        raise NoData("TPEx P/E table is empty")
    return {r[0].strip(): num(r[2]) for r in rows}


def fetch_pe(day: date, store: Path) -> tuple[dict[str, float | None], list[Snapshot]]:
    as_of = datetime.combine(day, time(18, 30), TPE)
    url1, url2 = BWIBBU_URL.format(d=day), TPEX_PE_URL.format(d=day)
    b1 = http_get(url1, min_interval=3.2)
    s1 = save_snapshot(store, f"twse.bwibbu.{day:%Y%m%d}", url1, "twse", as_of, b1)
    b2 = http_get(url2, min_interval=3.2)
    s2 = save_snapshot(store, f"tpex.pe.{day:%Y%m%d}", url2, "tpex", as_of, b2)
    return parse_tpex_pe(b2) | parse_twse_bwibbu(b1), [s1, s2]
