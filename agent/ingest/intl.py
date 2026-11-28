"""Overnight international quotes from Yahoo (vendor) and the US-session calendar."""
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from agent.ingest.http import http_get
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.ingest.yahoo import YahooSeries, fetch_yahoo_chart
from agent.timeutil import TPE

# SOX, TSMC ADR, Nasdaq, US 10-year yield, Brent, USD/TWD, and EWT (US-listed Taiwan ETF, a gap proxy); the AI
# sub-theme leaders (GPU, ASIC, memory, server, power, networking), Samsung and SK hynix, the VIX and Nasdaq futures.
LEADERS = ("NVDA", "AMD", "AVGO", "MU", "DELL", "SMCI", "VRT", "ANET")
KOREA = ("005930.KS", "000660.KS")
DEFAULT_SYMBOLS = ("^SOX", "TSM", "^IXIC", "^TNX", "BZ=F", "TWD=X", "EWT") + LEADERS + KOREA + ("^VIX", "NQ=F")
TRIGGER_SYMBOLS = ("^SOX", "TSM", "^TNX", "BZ=F")     # all the morning round waits for and tests (design §6.7)
AFTER_HOURS_SYMBOLS = ("NVDA", "TSM")                # the 07:30 morning round's after-hours triggers (11/13 design)
EXTENDED_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=5m&range=1d&includePrePost=true"
SUSPECT_ABS = 0.15            # a one-day move beyond this is treated as a bad vendor print, not as news
SUSPECT_BY_SYMBOL = {"^VIX": 3.0} | dict.fromkeys(LEADERS + KOREA, 0.5)    # fear spikes and earnings gaps are real


@dataclass(frozen=True)
class IntlQuote:
    symbol: str
    day: date
    close: float
    prev_close: float
    chg_pct: float


@dataclass(frozen=True)
class ExtendedQuote:
    symbol: str
    close: float          # the last regular session's close
    close_day: date       # that session's New York date
    last: float           # the latest trade, after hours included (the close when none came after it)
    at: datetime          # when it traded, Taipei time


def extended_quote_from_chart(body: bytes, symbol: str) -> ExtendedQuote | None:
    """A 5-minute chart with the pre- and post-market bars: the regular close from the chart's meta, the last bar
    with a price after it."""
    try:
        res = (json.loads(body).get("chart", {}).get("result") or [None])[0]
        meta = res["meta"]
        close, close_t, offset = float(meta["regularMarketPrice"]), int(meta["regularMarketTime"]), int(meta["gmtoffset"])
    except (TypeError, KeyError, ValueError):
        return None
    last, last_t = close, close_t
    closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    for t, c in zip(res.get("timestamp") or [], closes):
        if c is not None and t > last_t:
            last, last_t = float(c), t
    day = datetime.fromtimestamp(close_t + offset, timezone.utc).date()
    return ExtendedQuote(symbol, close, day, last, datetime.fromtimestamp(last_t, TPE))


def fetch_extended(symbols: tuple[str, ...] | list[str], store: Path, now: datetime
                   ) -> tuple[dict[str, ExtendedQuote], list[Snapshot]]:
    """The latest after-hours trade per symbol, and the snapshots that source them; a symbol that fails is left out."""
    out, snaps = {}, []
    for sym in symbols:
        url = EXTENDED_URL.format(sym=quote(sym))
        try:
            body = http_get(url, min_interval=0.8, tries=2, timeout=20)
        except Exception:
            continue
        snaps.append(save_snapshot(store, "vendor.yahoo_ext." + sym, url, "vendor", now, body))
        q = extended_quote_from_chart(body, sym)
        if q is not None:
            out[sym] = q
    return out, snaps


def intl_key(symbol: str) -> str:
    """One snapshot key, and so one D-Plan source, per quote: vendor.yahoo_intl.SOX, vendor.yahoo_intl.005930.KS."""
    return "vendor.yahoo_intl." + symbol.replace("^", "").replace("=", "_")


def expected_us_session(trade_date: date, us_holidays: list[date]) -> date:
    """The last US trading session before a Taiwan trade date (weekends and listed holidays skipped)."""
    d = trade_date - timedelta(days=1)
    while d.weekday() >= 5 or d in us_holidays:
        d -= timedelta(days=1)
    return d


def intl_quote_from_chart(s: YahooSeries, symbol: str) -> IntlQuote | None:
    if len(s.dates) < 2:
        return None
    close, prev = s.close[-1], s.close[-2]
    if not prev or abs(close / prev - 1) > SUSPECT_BY_SYMBOL.get(symbol, SUSPECT_ABS):
        return None
    return IntlQuote(symbol, s.dates[-1], close, prev, close / prev - 1)


def fetch_intl(symbols: tuple[str, ...] | list[str], store: Path, today: date | None = None
               ) -> tuple[dict[str, IntlQuote], list[Snapshot]]:
    today = today or date.today()
    quotes, snaps = {}, []
    for sym in symbols:
        try:
            s, snap = fetch_yahoo_chart(sym, today - timedelta(days=14), today, store, key=intl_key(sym))
        except RuntimeError:
            continue
        snaps.append(snap)
        q = intl_quote_from_chart(s, sym)
        if q:
            quotes[sym] = q
    return quotes, snaps


def fetch_us_week(symbols: tuple[str, ...] | list[str], store: Path, today: date) -> dict[str, YahooSeries]:
    """Two weeks of daily closes per symbol, for the Saturday review's US week; a symbol that fails is left out."""
    out = {}
    for sym in symbols:
        try:
            out[sym], _ = fetch_yahoo_chart(sym, today - timedelta(days=14), today, store, key=intl_key(sym))
        except RuntimeError:
            continue
    return out


def us_data_ready(quotes: dict[str, IntlQuote], expected: date) -> bool:
    """Ready once SOX shows the expected US session's close."""
    q = quotes.get("^SOX")
    return q is not None and q.day >= expected


def fetch_ftse_tw_futures(store: Path) -> tuple[IntlQuote | None, list[Snapshot]]:
    """No programmable source for SGX FTSE Taiwan futures was found on 2026-10-23 (Yahoo TWN=F/FTW=F 404,
    cnyes empty). Returns None, so the day-1 cash formula falls back to its wider band."""
    return None, []
