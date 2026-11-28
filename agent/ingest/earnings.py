"""Quarterly EPS from MOPS's income-statement summaries (綜合損益表彙總表, t163sb04) for the earnings-season factor
(design §6.3): standardized unexpected earnings against a seasonal random walk, since free data has no consensus.

The summaries are year-to-date, so a single quarter is this season's EPS minus the previous season's. Past seasons
are kept in history/eps_ytd.csv and fetched once; the season being reported is fetched again on every run.
"""
import csv
import statistics
from datetime import date, datetime, time
from pathlib import Path

import lxml.html

from agent.ingest.http import http_get
from agent.ingest.parsing import num
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

URL = ("https://mopsov.twse.com.tw/mops/web/ajax_t163sb04?encodeURIComponent=1&step=1&firstin=1&off=1&isQuery=Y"
       "&TYPEK={mkt}&year={roc}&season={season:02d}")
EPS_HEADER = "基本每股盈餘"
SEASON_END = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
Quarter = tuple[int, int]


def parse_ytd_eps(html: bytes) -> dict[str, float]:
    """Code → year-to-date basic EPS from every table on the page; each industry format puts the column elsewhere."""
    out = {}
    for table in lxml.html.fromstring(html.decode("utf-8", "replace")).iter("table"):
        rows = table.findall(".//tr")
        head = [c.text_content().strip() for c in rows[0]] if rows else []
        col = next((i for i, h in enumerate(head) if EPS_HEADER in h), None)
        if col is None:
            continue
        for row in rows[1:]:
            cells = [c.text_content().strip() for c in row]
            if len(cells) > col and cells[0].isdigit() and (v := num(cells[col])) is not None:
                out[cells[0]] = v
    return out


def fetch_ytd_eps(year: int, season: int, store: Path) -> tuple[dict[str, float], list[Snapshot]]:
    as_of = datetime.combine(date(year, *SEASON_END[season]), time(23, 59), TPE)
    out, snaps = {}, []
    for mkt in ("sii", "otc"):
        url = URL.format(mkt=mkt, roc=year - 1911, season=season)
        body = http_get(url, min_interval=3.2)
        snaps.append(save_snapshot(store, f"mops.t163sb04.{mkt}.{year}Q{season}", url, "mops", as_of, body))
        out.update(parse_ytd_eps(body))
    return out, snaps


def _back(q: Quarter, n: int) -> Quarter:
    i = q[0] * 4 + q[1] - 1 - n
    return i // 4, i % 4 + 1


def single_quarter(ytd: dict[Quarter, dict[str, float]]) -> dict[Quarter, dict[str, float]]:
    out = {}
    for (y, s), vals in ytd.items():
        if s == 1:
            out[(y, s)] = dict(vals)
        elif (prev := ytd.get((y, s - 1))) is not None:
            out[(y, s)] = {c: round(v - prev[c], 4) for c, v in vals.items() if c in prev}
    return out


def eps_sue(quarters: dict[Quarter, dict[str, float]], target: Quarter, history: int,
            min_history: int) -> dict[str, float | None]:
    """(EPS − EPS a year earlier) ÷ the standard deviation of that change over the previous `history` quarters, for
    every company that has reported `target`; None with fewer than `min_history` past changes or no spread."""
    now, year_ago = quarters.get(target, {}), quarters.get(_back(target, 4), {})
    out: dict[str, float | None] = {}
    for c, v in now.items():
        if c not in year_ago:
            continue
        past = []
        for k in range(1, history + 1):
            q = _back(target, k)
            a, b = quarters.get(q, {}).get(c), quarters.get(_back(q, 4), {}).get(c)
            if a is not None and b is not None:
                past.append(a - b)
        sd = statistics.stdev(past) if len(past) >= max(2, min_history) else 0.0
        out[c] = (v - year_ago[c]) / sd if sd > 0 else None
    return out


def _needed(target: Quarter, history: int) -> list[Quarter]:
    """Year-to-date seasons behind the single quarters target − history − 4 … target."""
    seasons = set()
    for k in range(history + 4 + 1):
        y, s = _back(target, k)
        seasons.add((y, s))
        if s > 1:
            seasons.add((y, s - 1))
    return sorted(seasons)


def _read(path: Path) -> dict[Quarter, dict[str, float]]:
    out: dict[Quarter, dict[str, float]] = {}
    if path.exists():
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                y, s = r["season"].split("Q")
                out.setdefault((int(y), int(s)), {})[r["code"]] = float(r["eps"])
    return out


def refresh_eps(path: Path, target: Quarter, history: int, store: Path) -> dict[Quarter, dict[str, float]]:
    """Every season the SUE needs: cached seasons stay, missing ones are fetched, the target season always is
    (companies keep filing until the deadline); a season with nothing filed is not kept. A refetch adds to what is
    on file: one market's page can come back as MOPS's 查詢過於頻繁 page, which parses as no filings."""
    cache = _read(path)
    for season in _needed(target, history):
        if season == target or season not in cache:
            vals, _ = fetch_ytd_eps(season[0], season[1], store)
            if vals:
                cache[season] = cache.get(season, {}) | vals
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["season", "code", "eps"])
        for (y, s), vals in sorted(cache.items()):
            w.writerows([f"{y}Q{s}", c, v] for c, v in sorted(vals.items()))
    return cache


def filed_codes(path: Path, quarter: list[int]) -> set[str]:
    """Companies whose `quarter` the cache holds: filed as of the last refresh."""
    return set(_read(path).get((int(quarter[0]), int(quarter[1])), {}))


def earnings_sue(path: Path, quarter: list[int], history: int, min_history: int, store: Path) -> dict[str, float]:
    """The factor's raw values for the season being reported: code → SUE, companies without one left out."""
    target = (int(quarter[0]), int(quarter[1]))
    sue = eps_sue(single_quarter(refresh_eps(path, target, history, store)), target, history, min_history)
    return {c: v for c, v in sue.items() if v is not None}
