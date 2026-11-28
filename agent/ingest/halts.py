"""Stocks halted on the trade date (停止交易): an order in a halted stock has no price to settle at, so the plan
neither buys nor sells it that day.

TWSE lists halts with a halt date and a resumption date; TPEx flags suspended securities in its altered-trading
list. (TWSE's TWT85U periodic call auctions still trade, so they are not halts.)
"""
import json
from datetime import date, datetime
from pathlib import Path

from agent.ingest.http import http_get
from agent.ingest.parsing import tw_date
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import now_tpe

TWSE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/TWTAWU"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_cmode"
YES = {"Y", "Ｙ"}


def parse_twse_halts(rows: list[dict], trade_date: date) -> set[str]:
    """Halted from the halt date until the resumption date (open-ended when there is none)."""
    out = set()
    for r in rows:
        start, resume = (r.get("TradingHaltDate") or "").strip(), (r.get("TradingResumptionDate") or "").strip()
        if start and tw_date(start) <= trade_date and (not resume or tw_date(resume) > trade_date):
            out.add(str(r.get("Code", "")).strip())
    return out - {""}


def parse_tpex_halts(rows: list[dict]) -> set[str]:
    return {str(r.get("SecuritiesCompanyCode", "")).strip() for r in rows
            if (r.get("SuspensionOfTrading") or "").strip() in YES} - {""}


def fetch_halts(trade_date: date, store: Path) -> tuple[set[str], list[Snapshot]]:
    halted, snaps = set(), []
    as_of: datetime = now_tpe()
    for key, url, authority, parse in (("twse.twtawu", TWSE_URL, "twse", lambda rows: parse_twse_halts(rows, trade_date)),
                                       ("tpex.cmode", TPEX_URL, "tpex", parse_tpex_halts)):
        body = http_get(url, min_interval=1.0)
        snaps.append(save_snapshot(store, key, url, authority, as_of, body))
        halted |= parse(json.loads(body.decode("utf-8-sig")))
    return halted, snaps
