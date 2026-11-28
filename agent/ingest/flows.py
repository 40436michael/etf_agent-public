"""Per-stock institutional net buying: TWSE T86 and TPEx daily trading by the three institutions."""
import json
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

from agent.ingest.http import http_get
from agent.ingest.parsing import NoData, for_day, num, twse_ok
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

T86_URL = "https://www.twse.com.tw/rwd/zh/fund/T86?date={d:%Y%m%d}&selectType=ALLBUT0999&response=json"
TPEX_URL = "https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={d:%Y/%m/%d}&response=json"
# T86: 外陸資買賣超股數(不含外資自營商) is column 4, 投信買賣超股數 column 10.
# TPEx: seven groups of (buy, sell, net) after code and name; foreign ex-dealers net = 4, trust net = 13.
T86_FOREIGN, T86_TRUST = 4, 10
TPEX_FOREIGN, TPEX_TRUST = 4, 13


@dataclass(frozen=True)
class InstFlow:
    code: str
    day: date
    foreign_net_shares: int
    trust_net_shares: int


def parse_twse_t86(body: bytes, day: date) -> dict[str, InstFlow]:
    d = for_day(twse_ok(json.loads(body)), day, "T86")
    return {r[0].strip(): InstFlow(r[0].strip(), day, int(num(r[T86_FOREIGN]) or 0), int(num(r[T86_TRUST]) or 0))
            for r in d.get("data", [])}


def parse_tpex_insti(body: bytes, day: date) -> dict[str, InstFlow]:
    d = for_day(json.loads(body), day, "TPEx institutional")
    rows = next((t["data"] for t in d.get("tables", []) if t.get("data")), None)
    if not rows:
        raise NoData("TPEx institutional table is empty")
    return {r[0].strip(): InstFlow(r[0].strip(), day, int(num(r[TPEX_FOREIGN]) or 0), int(num(r[TPEX_TRUST]) or 0))
            for r in rows}


def fetch_inst_flows(day: date, store: Path) -> tuple[dict[str, InstFlow], list[Snapshot]]:
    as_of = datetime.combine(day, time(18, 30), TPE)
    url1, url2 = T86_URL.format(d=day), TPEX_URL.format(d=day)
    b1 = http_get(url1, min_interval=3.2)
    s1 = save_snapshot(store, f"twse.t86.{day:%Y%m%d}", url1, "twse", as_of, b1)
    b2 = http_get(url2, min_interval=3.2)
    s2 = save_snapshot(store, f"tpex.insti.{day:%Y%m%d}", url2, "tpex", as_of, b2)
    return parse_tpex_insti(b2, day) | parse_twse_t86(b1, day), [s1, s2]
