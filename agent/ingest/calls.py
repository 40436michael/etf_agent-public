"""Earnings calls (法人說明會) from MOPS's monthly calendar (t100sb02_1): the event flags Claude sees, and the rows
kept in history/events.csv for a later catalyst factor (research note A1, 2026-10-24).

A row's date is a single day, or a range for a roadshow or a broker's conference. Free-text notes such as a
typhoon postponement are not read.
"""
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import lxml.html

from agent.ingest.http import http_get
from agent.ingest.parsing import tw_date
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import now_tpe

URL = ("https://mopsov.twse.com.tw/mops/web/ajax_t100sb02_1?encodeURIComponent=1&step=1&firstin=1&off=1"
       "&TYPEK={mkt}&year={roc}&month={month}")
DATE = re.compile(r"\d{2,3}/\d{1,2}/\d{1,2}")
TIME = re.compile(r"\d{1,2}:\d{2}")


@dataclass(frozen=True)
class Call:
    code: str
    start: date
    end: date
    time: str          # 'HH:MM', or '' when not given
    source: str        # mops.calls.sii or mops.calls.otc


def parse_calls(html: bytes, source: str) -> list[Call]:
    """Every data row of the calendar once, in page order."""
    out: dict[Call, None] = {}
    for row in lxml.html.fromstring(html.decode("utf-8", "replace")).iter("tr"):
        cells = [c.text_content().strip() for c in row]
        if len(cells) < 4 or not cells[0].isdigit():
            continue
        days = [tw_date(d) for d in DATE.findall(cells[2])]
        if not days:
            continue
        hhmm = TIME.search(cells[3])
        out[Call(cells[0], days[0], days[-1], hhmm.group(0) if hhmm else "", source)] = None
    return list(out)


def months_for(start: date, end: date) -> list[tuple[int, int]]:
    out, (y, m) = [], (start.year, start.month)
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def fetch_calls(months: list[tuple[int, int]], store: Path) -> tuple[list[Call], list[Snapshot]]:
    calls: dict[Call, None] = {}
    snaps = []
    for y, m in months:
        for mkt in ("sii", "otc"):
            url = URL.format(mkt=mkt, roc=y - 1911, month=m)
            body = http_get(url, min_interval=3.2)
            snaps.append(save_snapshot(store, f"mops.calls.{mkt}.{y}{m:02d}", url, "mops", now_tpe(), body))
            calls |= dict.fromkeys(parse_calls(body, f"mops.calls.{mkt}"))
    return list(calls), snaps
