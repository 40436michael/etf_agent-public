"""Daily regime-indicator panel: TAIEX, OTC index, TWSE foreign net value, listed breadth, SOX, USD/TWD."""
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from agent.ingest.cnyes import fetch_cnyes_history
from agent.ingest.http import http_get
from agent.ingest.intl import IntlQuote
from agent.ingest.market import (BFI82U_URL, FMTQIK_URL, MI_INDEX_URL, MarketDay, parse_bfi82u_foreign, parse_fmtqik,
                                 parse_mi_index_breadth)
from agent.ingest.parsing import NoData
from agent.ingest.snapshots import save_snapshot
from agent.ingest.yahoo import fetch_yahoo_chart
from agent.timeutil import TPE

PANEL_COLUMNS = ("TAIEX", "OTC", "FOREIGN_NET", "UP_RATIO", "SOX", "TWD")


def append_market_day(panel: pd.DataFrame, m: MarketDay | None, sox: IntlQuote | None, twd: IntlQuote | None,
                      day: date | None = None) -> pd.DataFrame:
    """`m` None (the exchange's data could not be fetched) still writes `day`'s row, with the market columns empty:
    the regime's n-day changes count rows, and a missing row would stretch every later 5-day change by a day."""
    row = {"TAIEX": m.taiex_close, "OTC": m.otc_close, "FOREIGN_NET": m.foreign_net_value,
           "UP_RATIO": m.up_count / (m.up_count + m.down_count) if m.up_count + m.down_count else None} if m else {}
    row |= {"SOX": sox.close if sox else None, "TWD": twd.close if twd else None}
    out = panel.copy()
    out.loc[m.day if m else day] = [float("nan") if row.get(c) is None else row[c] for c in PANEL_COLUMNS]
    return out.sort_index()


def _month_starts(start: date, end: date) -> list[date]:
    d, out = start.replace(day=1), []
    while d <= end:
        out.append(d)
        d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def build_market_panel(start: date, end: date, store: Path) -> pd.DataFrame:
    """One-time backfill: FMTQIK per month, MI_INDEX and BFI82U per day (about 500 requests), cnyes OTC01,
    Yahoo ^SOX and TWD=X. Every response is kept as a snapshot."""
    from datetime import datetime, time
    taiex: dict[date, float] = {}
    for m in _month_starts(start, end):
        url = FMTQIK_URL.format(d=m)
        body = http_get(url, min_interval=3.2)
        save_snapshot(store, f"twse.fmtqik.{m:%Y%m}", url, "twse", datetime.combine(m, time(18, 30), TPE), body)
        taiex.update({d: c for d, (c, _) in parse_fmtqik(body).items() if start <= d <= end})
    up_ratio, foreign = {}, {}
    for d in sorted(taiex):
        as_of = datetime.combine(d, time(18, 30), TPE)
        try:
            u = MI_INDEX_URL.format(d=d)
            b = http_get(u, min_interval=3.2)
            save_snapshot(store, f"twse.mi_index.{d:%Y%m%d}", u, "twse", as_of, b)
            up, down = parse_mi_index_breadth(b)
            up_ratio[d] = up / (up + down) if up + down else float("nan")
            u = BFI82U_URL.format(d=d)
            b = http_get(u, min_interval=3.2)
            save_snapshot(store, f"twse.bfi82u.{d:%Y%m%d}", u, "twse", as_of, b)
            foreign[d] = parse_bfi82u_foreign(b)
        except NoData:
            continue
    otc, _ = fetch_cnyes_history("TWS:OTC01:INDEX", start, end, store)
    sox, _ = fetch_yahoo_chart("^SOX", start, end, store, key="vendor.yahoo_intl.SOX.history")
    twd, _ = fetch_yahoo_chart("TWD=X", start, end, store, key="vendor.yahoo_intl.TWD_X.history")
    sox_map, twd_map = dict(zip(sox.dates, sox.close)), dict(zip(twd.dates, twd.close))
    days = sorted(taiex)
    return pd.DataFrame({"TAIEX": [taiex[d] for d in days],
                         "OTC": [otc.get(d, float("nan")) for d in days],
                         "FOREIGN_NET": [foreign.get(d, float("nan")) for d in days],
                         "UP_RATIO": [up_ratio.get(d, float("nan")) for d in days],
                         "SOX": [sox_map.get(d, float("nan")) for d in days],
                         "TWD": [twd_map.get(d, float("nan")) for d in days]}, index=days)
