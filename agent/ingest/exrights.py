"""Ex-rights / ex-dividend results (TWSE TWT49U, TPEx tpex_exright_daily) for adjusting official closes."""
import json
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

from agent.ingest.http import http_get
from agent.ingest.parsing import num, tw_date, twse_ok
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

TWT49U_URL = "https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate={a:%Y%m%d}&endDate={b:%Y%m%d}&response=json"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_exright_daily"


@dataclass(frozen=True)
class ExRight:
    code: str
    ex_date: date
    cash_dividend: float
    stock_ratio: float     # new shares per share held; 緯穎's 1:2.98 is 1.98


def parse_twse_twt49u(body: bytes) -> list[ExRight]:
    """TWT49U gives one combined value; split it by the 權/息 column. 權息 rows are rare and are booked as
    an equivalent stock ratio (the price factor stays exact; only the cash/stock split is approximate)."""
    d = twse_ok(json.loads(body))
    out = []
    for r in d["data"]:
        prev, ref, combined, kind = num(r[3]), num(r[4]), num(r[5]) or 0.0, r[6].strip()
        if not prev or not ref:
            continue
        if kind == "息":
            out.append(ExRight(r[1].strip(), tw_date(r[0]), combined, 0.0))
        else:
            out.append(ExRight(r[1].strip(), tw_date(r[0]), 0.0, prev / ref - 1))
    return out


def parse_tpex_exright(body: bytes) -> list[ExRight]:
    out = []
    for r in json.loads(body):
        prev, ref = num(r["ClosePriceBeforeExRightsDiviend"]), num(r["ExRightsDiviendQuote"])
        cash = num(r["CashDividend"]) or 0.0
        if not prev or not ref:
            continue
        out.append(ExRight(r["SecuritiesCompanyCode"].strip(), tw_date(r["Date"]), cash, (prev - cash) / ref - 1))
    return out


def fetch_ex_rights(start: date, end: date, store: Path) -> tuple[list[ExRight], list[Snapshot]]:
    as_of = datetime.combine(end, time(18, 30), TPE)
    url1 = TWT49U_URL.format(a=start, b=end)
    b1 = http_get(url1, min_interval=3.2)
    s1 = save_snapshot(store, f"twse.twt49u.{start:%Y%m%d}_{end:%Y%m%d}", url1, "twse", as_of, b1)
    b2 = http_get(TPEX_URL)
    s2 = save_snapshot(store, "tpex.exright_daily", TPEX_URL, "tpex", as_of, b2)
    events = parse_twse_twt49u(b1) + [e for e in parse_tpex_exright(b2) if start <= e.ex_date <= end]
    return events, [s1, s2]
