"""Official daily quotes: TWSE STOCK_DAY_ALL and TPEx mainboard close quotes (OpenAPI, latest day only), with the
exchanges' own daily-quote pages as the fallback when the OpenAPI file still holds an earlier day."""
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

from agent.ingest.http import http_get
from agent.ingest.parsing import num as _num
from agent.ingest.parsing import tw_date
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

TWSE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
TWSE_WEB_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={d:%Y%m%d}&type=ALLBUT0999&response=json"
TPEX_WEB_URL = ("https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php"
                "?l=zh-tw&o=json&d={roc}")
CONTENT_TIME = time(18, 30)


class StaleData(RuntimeError):
    """The payload describes a different day than the one asked for."""


@dataclass(frozen=True)
class DailyQuote:
    code: str
    day: date
    close: float | None
    volume: int           # shares
    value: float          # NTD
    change: float | None


def _check_day(rows: list[dict], day: date) -> None:
    days = {tw_date(r["Date"]) for r in rows if r.get("Date")}
    if days and days != {day}:
        raise StaleData(f"payload is for {sorted(days)}, expected {day}")


def parse_twse_stock_day_all(body: bytes, day: date) -> dict[str, DailyQuote]:
    rows = json.loads(body)
    _check_day(rows, day)
    return {r["Code"]: DailyQuote(r["Code"], day, _num(r["ClosingPrice"]), int(_num(r["TradeVolume"]) or 0),
                                  _num(r["TradeValue"]) or 0.0, _num(r["Change"]))
            for r in rows}


def parse_tpex_daily_close(body: bytes, day: date) -> dict[str, DailyQuote]:
    rows = json.loads(body)
    _check_day(rows, day)
    return {r["SecuritiesCompanyCode"]: DailyQuote(r["SecuritiesCompanyCode"], day, _num(r["Close"]),
                                                   int(_num(r["TradingShares"]) or 0),
                                                   _num(r["TransactionAmount"]) or 0.0, _num(r["Change"]))
            for r in rows}


def twse_web_url(day: date) -> str:
    return TWSE_WEB_URL.format(d=day)


def tpex_web_url(day: date) -> str:
    return TPEX_WEB_URL.format(roc=f"{day.year - 1911}/{day:%m/%d}")


def _web_table(body: bytes, day: date, need: set[str]) -> tuple[dict[str, int], list[list]]:
    d = json.loads(body)
    if str(d.get("stat", "")).lower() != "ok" or str(d.get("date")) != f"{day:%Y%m%d}":
        raise StaleData(f"page is for {d.get('date')} ({d.get('stat')}), expected {day}")
    tables = [t for t in d.get("tables") or [] if need <= set(t.get("fields") or [])]
    if not tables:
        raise StaleData(f"no daily quotes table on the page for {day}")
    t = max(tables, key=lambda t: len(t.get("data") or []))
    return {f: i for i, f in enumerate(t["fields"])}, t["data"]


def parse_twse_web(body: bytes, day: date) -> dict[str, DailyQuote]:
    """TWSE MI_INDEX (ALLBUT0999): the exchange's own page of every listed stock's close."""
    i, rows = _web_table(body, day, {"證券代號", "收盤價", "成交股數", "成交金額", "漲跌(+/-)", "漲跌價差"})
    out = {}
    for r in rows:
        code = str(r[i["證券代號"]]).strip()
        sign, diff = re.sub(r"<[^>]+>", "", str(r[i["漲跌(+/-)"]])).strip(), _num(r[i["漲跌價差"]])
        change = None if sign == "X" or diff is None else (-diff if sign == "-" else diff)
        out[code] = DailyQuote(code, day, _num(r[i["收盤價"]]), int(_num(r[i["成交股數"]]) or 0),
                               _num(r[i["成交金額"]]) or 0.0, change)
    return out


def parse_tpex_web(body: bytes, day: date) -> dict[str, DailyQuote]:
    """TPEx daily close quotes page: every OTC security's close."""
    i, rows = _web_table(body, day, {"代號", "收盤", "漲跌", "成交股數", "成交金額(元)"})
    return {(code := str(r[i["代號"]]).strip()): DailyQuote(code, day, _num(r[i["收盤"]]), int(_num(r[i["成交股數"]]) or 0),
                                                            _num(r[i["成交金額(元)"]]) or 0.0, _num(r[i["漲跌"]]))
            for r in rows}


def _market(day: date, store: Path, key: str, authority: str, api: tuple, web: tuple,
            interval: float) -> tuple[dict[str, DailyQuote], Snapshot]:
    """One market's closes: the OpenAPI file, or the exchange's page when that file still holds an earlier day.
    Only the payload used is kept as the snapshot; if both are stale, StaleData reaches the caller, which retries."""
    url, parse = api
    body = http_get(url, min_interval=interval)
    try:
        quotes = parse(body, day)
    except StaleData:
        url, parse = web
        body = http_get(url, min_interval=interval)
        quotes = parse(body, day)
    return quotes, save_snapshot(store, key, url, authority, datetime.combine(day, CONTENT_TIME, TPE), body)


def fetch_daily_quotes(day: date, store: Path) -> tuple[dict[str, DailyQuote], list[Snapshot]]:
    twse, s1 = _market(day, store, "twse.stock_day_all", "twse", (TWSE_URL, parse_twse_stock_day_all),
                       (twse_web_url(day), parse_twse_web), 3.2)
    tpex, s2 = _market(day, store, "tpex.daily_close", "tpex", (TPEX_URL, parse_tpex_daily_close),
                       (tpex_web_url(day), parse_tpex_web), 1.0)
    return tpex | twse, [s1, s2]
