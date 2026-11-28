"""Per-stock SBL short sales (借券賣出, shares sold that day): TWSE TWT93U and the TPEx table of the same name, both
信用額度總量管制餘額表. The factor reads them a day late, as the research did (design §6.3, research
2026-10-31); the day's figures are kept in history/sbl_short.csv."""
import json
from collections.abc import Callable
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from agent.ingest.http import http_get
from agent.ingest.parsing import NoData, num, twse_ok
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

TWT93U_URL = "https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U?date={d:%Y%m%d}&response=json"
TPEX_SBL_URL = "https://www.tpex.org.tw/www/zh-tw/margin/sbl?date={d:%Y/%m/%d}&response=json"
# code, name, six columns of short selling (融券), then SBL: previous balance, sold today, returned, adjusted, ...
SOLD = 9


def _rows(rows: list | None, d: dict, day: date, what: str) -> dict[str, int]:
    if str(d.get("date")) != f"{day:%Y%m%d}":
        raise NoData(f"{what} is for {d.get('date')}, not {day}")
    if not rows:                                   # a day not published yet (or not traded) answers with no rows
        raise NoData(f"{what} has no rows for {day}")
    return {str(r[0]).strip(): int(num(r[SOLD]) or 0) for r in rows}


def parse_twse_twt93u(body: bytes, day: date) -> dict[str, int]:
    d = twse_ok(json.loads(body))
    return _rows(d.get("data"), d, day, "TWT93U")


def parse_tpex_sbl(body: bytes, day: date) -> dict[str, int]:
    d = json.loads(body)
    return _rows(next((t["data"] for t in d.get("tables", []) if t.get("data")), None), d, day, "TPEx SBL")


def fetch_sbl_day(day: date, store: Path) -> tuple[dict[str, int], list[Snapshot]]:
    as_of = datetime.combine(day, time(21, 30), TPE)
    url1, url2 = TWT93U_URL.format(d=day), TPEX_SBL_URL.format(d=day)
    b1 = http_get(url1, min_interval=3.2)
    s1 = save_snapshot(store, f"twse.twt93u.{day:%Y%m%d}", url1, "twse", as_of, b1)
    b2 = http_get(url2, min_interval=3.2)
    s2 = save_snapshot(store, f"tpex.sbl.{day:%Y%m%d}", url2, "tpex", as_of, b2)
    return parse_tpex_sbl(b2, day) | parse_twse_twt93u(b1, day), [s1, s2]


def read_sbl_history(path: Path) -> pd.DataFrame:
    if not Path(path).exists():
        return pd.DataFrame()
    f = pd.read_csv(path, index_col=0, converters={"date": str})
    f.index = [date.fromisoformat(x) for x in f.index]
    f.columns = [str(c) for c in f.columns]
    return f.astype(float)


def update_sbl_history(path: Path, days: list[date], store: Path, codes: set[str],
                       fetch: Callable = fetch_sbl_day, max_fetch: int = 25) -> tuple[pd.DataFrame, list[str]]:
    """The stored days plus those of `days` not stored yet (at most `max_fetch` per run, the newest), the stock
    list's columns only; a day that fails is left out with a note and tried again next run."""
    path = Path(path)
    frame = read_sbl_history(path)
    have = set(frame.index)
    todo = [d for d in sorted(days) if d not in have][-max_fetch:]
    rows, notes = {}, []
    for d in todo:
        try:
            sold, _ = fetch(d, store)
        except Exception as e:          # not published yet, or a site down: a stock short of days scores z 0
            notes.append(f"借券賣出 {d:%m-%d}：{type(e).__name__}: {e}"[:160])
            continue
        rows[d] = {c: float(v) for c, v in sold.items() if c in codes}
    if rows:
        new = pd.DataFrame.from_dict(rows, orient="index")
        frame = pd.concat([frame, new]).sort_index() if not frame.empty else new.sort_index()
        frame = frame[sorted(frame.columns)]
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(path, index_label="date")
    return frame, notes
