"""Monthly revenue from the MOPS summary pages (公開資訊觀測站每月營收彙總表), in thousand NTD.

Each month has four pages: listed and OTC, domestic (_0) and foreign/KY companies (_1).
"""
import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from agent.ingest.http import http_get
from agent.ingest.parsing import num
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

PAGE_URL = "https://mopsov.twse.com.tw/nas/t21/{mkt}/t21sc03_{roc}_{m}_{foreign}.html"
PAGES = (("sii", 0), ("sii", 1), ("otc", 0), ("otc", 1))
ROW = re.compile(r"<tr align=right><td align=center>(\d{4})</td><td align=left>[^<]*</td>"
                 r"<td nowrap>\s*([-\d,.]+)\s*</td>", re.I)


@dataclass(frozen=True)
class MonthRevenue:
    code: str
    year: int
    month: int
    revenue: float       # thousand NTD


def latest_available_month(asof: date, available_day: int = 11) -> tuple[int, int]:
    """Month m is complete, and used for every stock, from day `available_day` of month m+1 (the legal deadline is
    the 10th); before that a stock that has already filed uses it (agent.features.factors.revenue_factors)."""
    y, m = asof.year, asof.month - (1 if asof.day >= available_day else 2)
    while m < 1:
        y, m = y - 1, m + 12
    return y, m


def parse_mops_revenue_html(html: bytes, year: int, month: int) -> dict[str, MonthRevenue]:
    text = html.decode("cp950", errors="replace")
    out = {}
    for code, value in ROW.findall(text):
        v = num(value)
        if v is not None:
            out[code] = MonthRevenue(code, year, month, v)
    return out


def fetch_month_revenue(year: int, month: int, store: Path) -> tuple[dict[str, MonthRevenue], list[Snapshot]]:
    as_of = datetime.combine(date(year, month, calendar.monthrange(year, month)[1]), time(23, 59), TPE)
    out, snaps = {}, []
    for mkt, foreign in PAGES:
        url = PAGE_URL.format(mkt=mkt, roc=year - 1911, m=month, foreign=foreign)
        body = http_get(url, min_interval=3.2)
        snaps.append(save_snapshot(store, f"mops.revenue.{mkt}{foreign}.{year}{month:02d}", url, "mops", as_of, body))
        out.update(parse_mops_revenue_html(body, year, month))
    return out, snaps


def _months_back(y: int, m: int, n: int) -> list[tuple[int, int]]:
    out = []
    for _ in range(n):
        out.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def _frame(rows: dict[tuple[int, int], dict[str, float]]) -> pd.DataFrame:
    keys = sorted(rows)
    return pd.DataFrame([rows[k] for k in keys], index=pd.MultiIndex.from_tuples(keys, names=["year", "month"]))


def update_revenue_panel(path: Path, asof: date, months: int, store: Path, available_day: int = 11) -> pd.DataFrame:
    """Rows indexed by (year, month), one column per stock code; fetches only the months not stored yet. Before day
    `available_day`, last month's pages are still being filled in: they are fetched again on every run and added to
    the panel returned for the companies that have filed, but never stored, so the file keeps complete months only
    and gets last month once the 10th has passed. (A replay of an earlier date in those days would see filings made
    after it.)"""
    path = Path(path)
    rows: dict[tuple[int, int], dict[str, float]] = {}
    if path.exists():
        old = pd.read_csv(path, index_col=0, converters={"ym": str})
        old.columns = [str(c) for c in old.columns]
        for ym, row in old.iterrows():
            y, m = (int(x) for x in str(ym).split("-"))
            rows[(y, m)] = row.dropna().to_dict()
    for ym in _months_back(*latest_available_month(asof, available_day), months):
        if ym not in rows:
            got, _ = fetch_month_revenue(ym[0], ym[1], store)
            rows[ym] = {c: r.revenue for c, r in got.items()}
    out = _frame(rows)
    out.index = [f"{y}-{m:02d}" for y, m in out.index]
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index_label="ym")
    if asof.day < available_day:
        y, m = (asof.year, asof.month - 1) if asof.month > 1 else (asof.year - 1, 12)
        got, _ = fetch_month_revenue(y, m, store)
        rows[(y, m)] = {c: r.revenue for c, r in got.items()}
    return _frame(rows)
