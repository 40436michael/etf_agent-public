"""The exchanges' attention (注意股) and disposition (處置股) lists (research note A3, 2026-10-24): short-term
overheating the exchanges flag. Contest orders fill at the day's average price whatever the measures, so the lists
become holding flags and a fact for Claude; nothing is banned.
"""
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from agent.ingest.http import http_get
from agent.ingest.parsing import tw_date
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import now_tpe

SOURCES = {"twse.notice": ("https://openapi.twse.com.tw/v1/announcement/notice", "twse", "attention"),
           "twse.punish": ("https://openapi.twse.com.tw/v1/announcement/punish", "twse", "disposition"),
           "tpex.warning": ("https://www.tpex.org.tw/openapi/v1/tpex_trading_warning_information", "tpex", "attention"),
           "tpex.disposal": ("https://www.tpex.org.tw/openapi/v1/tpex_disposal_information", "tpex", "disposition")}
DAY = re.compile(r"\d{2,3}/\d{1,2}/\d{1,2}|\d{6,7}")
ATTENTION_DAYS = 7         # an attention notice older than a week is no longer news


@dataclass(frozen=True)
class Notice:
    code: str
    kind: str          # attention, disposition
    start: date        # the announcement day for attention
    end: date
    source: str


def parse_notices(rows: list[dict], kind: str, source: str) -> list[Notice]:
    """Attention rows carry their day; disposition rows their period (115/10/20～115/10/27 or 1151022~1151029)."""
    out = []
    for r in rows:
        code = str(r.get("Code") or r.get("SecuritiesCompanyCode") or "").strip()
        days = [tw_date(d) for d in DAY.findall(str(r.get("DispositionPeriod" if kind == "disposition" else "Date") or ""))]
        if code and days:
            out.append(Notice(code, kind, days[0], days[-1], source))
    return out


def fetch_notices(key: str, store: Path) -> tuple[list[Notice], list[Snapshot]]:
    url, authority, kind = SOURCES[key]
    body = http_get(url, min_interval=1.0)
    snap = save_snapshot(store, key, url, authority, now_tpe(), body)
    return parse_notices(json.loads(body.decode("utf-8-sig")), kind, key), [snap]


def active_notices(notices: list[Notice], asof: date, trade_date: date) -> dict[str, tuple[Notice, ...]]:
    """Code → its latest attention notice of the past week and its disposition reaching the as-of or trade date."""
    best: dict[tuple[str, str], Notice] = {}
    for n in notices:
        live = (n.start >= asof - timedelta(days=ATTENTION_DAYS) if n.kind == "attention"
                else n.end >= asof and n.start <= trade_date)
        if live and ((n.code, n.kind) not in best or (n.end, n.start) > (best[n.code, n.kind].end, best[n.code, n.kind].start)):
            best[n.code, n.kind] = n
    out: dict[str, tuple[Notice, ...]] = {}
    for (code, _), n in sorted(best.items()):
        out[code] = out.get(code, ()) + (n,)
    return out
