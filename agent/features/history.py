"""Adjusted daily price history: Yahoo backfill once, then official closes appended and adjusted for ex-rights.

Frames are indexed by datetime.date with one column per stock code. Only ratios of adj_close matter
(returns, momentum, volatility, beta), so appended days continue the series with the reference-price factor.
"""
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from agent.ingest.cnyes import fetch_cnyes_history
from agent.ingest.exrights import ExRight
from agent.ingest.quotes import DailyQuote
from agent.ingest.yahoo import fetch_yahoo_chart
from agent.universe import StockInfo

FRAMES = ("adj_close", "close", "value")
# 3718 中光電投控 replaced 5371 中光電 1:1 on 2026-09-03; Yahoo dropped 5371, so it comes from cnyes.
PREDECESSORS = (("3718", "5371", "TWS:5371:STOCK", date(2026, 9, 3)),)


@dataclass
class History:
    adj_close: pd.DataFrame
    close: pd.DataFrame
    value: pd.DataFrame        # traded value in NTD (Yahoo days: close × volume; official days: TradeValue)

    def save(self, d: Path) -> None:
        d = Path(d)
        d.mkdir(parents=True, exist_ok=True)
        for name in FRAMES:
            getattr(self, name).to_csv(d / f"{name}.csv", index_label="date")

    @classmethod
    def load(cls, d: Path) -> "History":
        frames = []
        for name in FRAMES:
            f = pd.read_csv(Path(d) / f"{name}.csv", index_col=0, converters={"date": str}).astype(float)
            f.index = [date.fromisoformat(str(x)) for x in f.index]
            f.columns = [str(c) for c in f.columns]
            frames.append(f)
        return cls(*frames)


def adjust_factor(prev_close: float, cash_dividend: float, stock_ratio: float) -> float:
    """Reference price ÷ previous close: (prev − cash) ÷ (1 + stock ratio) ÷ prev."""
    return (prev_close - cash_dividend) / (1 + stock_ratio) / prev_close


def _last(series: pd.Series, before: date) -> float | None:
    s = series[[d < before for d in series.index]].dropna()
    return None if s.empty else float(s.iloc[-1])


def flag_anomalies(h: History, day: date, limit: float = 0.105) -> list[str]:
    """Adjusted one-day moves beyond ±10.5% (listing transfers, par changes, swaps) — check before use."""
    if day not in h.adj_close.index:
        return []
    notes = []
    for code in h.adj_close.columns:
        now, prev = h.adj_close.at[day, code], _last(h.adj_close[code], day)
        if prev and not math.isnan(now) and abs(now / prev - 1) > limit:
            notes.append(f"{code}: adjusted move {now / prev - 1:+.1%} on {day}")
    return notes


def append_official_day(h: History, day: date, quotes: dict[str, DailyQuote], ex_rights: list[ExRight]) -> list[str]:
    """Every ex-date after a stock's previous close and up to `day` adjusts it, not only one on `day`: a night
    without a run leaves a gap in the history, and an ex-date inside it would read as a fall."""
    events: dict[str, list[ExRight]] = {}
    for e in sorted(ex_rights, key=lambda e: e.ex_date):
        if e.ex_date <= day:
            events.setdefault(e.code, []).append(e)
    for name in FRAMES:
        frame = getattr(h, name)
        if day not in frame.index:
            frame.loc[day] = float("nan")
            setattr(h, name, frame.sort_index())
    for code in h.close.columns:
        q = quotes.get(code)
        if q is None or q.close is None:
            continue
        closes = h.close[code]
        before = closes[[d < day for d in closes.index]].dropna()
        prev_close, prev_adj = _last(closes, day), _last(h.adj_close[code], day)
        h.close.at[day, code] = q.close
        h.value.at[day, code] = q.value
        if prev_close and prev_adj:
            ref = prev_close
            for e in events.get(code, ()):
                if e.ex_date > before.index[-1]:
                    ref *= adjust_factor(ref, e.cash_dividend, e.stock_ratio)
            h.adj_close.at[day, code] = prev_adj * q.close / ref
        else:
            h.adj_close.at[day, code] = q.close
    return flag_anomalies(h, day)


def splice_predecessor(h: History, new_code: str, old_code: str, swap_date: date) -> None:
    """Fill new_code's history before swap_date from old_code (a 1:1 share swap)."""
    for name in FRAMES:
        f = getattr(h, name)
        before = [d < swap_date for d in f.index]
        f.loc[before, new_code] = f.loc[before, old_code]


def backfill_yahoo(universe: dict[str, StockInfo], start: date, end: date, store: Path) -> tuple[History, list[str]]:
    """One Yahoo request per stock (.TW listed, .TWO OTC) plus the predecessors; returns notes for gaps."""
    cols: dict[str, dict[str, pd.Series]] = {n: {} for n in FRAMES}
    notes = []
    for code, info in universe.items():
        symbol = code + (".TW" if info.market == "twse" else ".TWO")
        try:
            s, _ = fetch_yahoo_chart(symbol, start, end, store, key=f"vendor.yahoo.{code}")
        except RuntimeError as e:
            notes.append(f"{code}: Yahoo failed ({e})")
            continue
        if not s.dates:
            notes.append(f"{code}: Yahoo returned no bars")
            continue
        cols["adj_close"][code] = pd.Series(s.adj, index=s.dates)
        cols["close"][code] = pd.Series(s.close, index=s.dates)
        cols["value"][code] = pd.Series([c * v for c, v in zip(s.close, s.volume)], index=s.dates)
    for new, old, cnyes_symbol, swap in PREDECESSORS:
        try:
            closes, _ = fetch_cnyes_history(cnyes_symbol, start, end, store)
        except RuntimeError as e:
            notes.append(f"{old}: cnyes failed ({e})")
            continue
        series = pd.Series(closes).sort_index()
        cols["adj_close"][old] = series
        cols["close"][old] = series
        cols["value"][old] = series * float("nan")
    frames = [pd.DataFrame(cols[n]).sort_index() for n in FRAMES]
    h = History(*frames)
    for new, old, _, swap in PREDECESSORS:
        if new in h.close.columns and old in h.close.columns:
            splice_predecessor(h, new, old, swap)
            notes.append(f"{new}: spliced with {old} before {swap} (raw closes, dividends not adjusted)")
    return h, notes
