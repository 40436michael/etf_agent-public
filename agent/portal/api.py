"""Read-only portal API calls from inside the logged-in page (design §5.6): the submission window, the DataPack,
the orders the platform lists for the coming trade date and the fills of every settled day."""
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from playwright.sync_api import Page

from agent.ingest.datapack import load_datapack
from agent.portal.session import FETCH, SessionExpired, api_get
from agent.timeutil import parse_iso


@dataclass(frozen=True)
class SubmissionStatus:
    date: date
    is_trading_day: bool
    window_open: bool
    window_state: str
    trading_day: date | None
    rehearsal_open: bool
    rehearsal_day: date | None
    dplan_status: str
    submitted_at: datetime | None
    attempts_used: int
    attempts_remaining: int
    prospectus_status: str


def _day(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def parse_status(d: dict) -> SubmissionStatus:
    """`/api/submissions/today/` as read on 10/23 (tests/fixtures/portal/today_20261023.json)."""
    w, r, p = d.get("window") or {}, d.get("rehearsal") or {}, d.get("dplan") or {}
    return SubmissionStatus(
        date=date.fromisoformat(d["date"]), is_trading_day=bool(d.get("is_trading_day")),
        window_open=bool(w.get("is_open")), window_state=str(w.get("state")), trading_day=_day(w.get("trading_day")),
        rehearsal_open=r.get("state") == "open", rehearsal_day=_day(r.get("trading_day")),
        dplan_status=str(p.get("status")),
        submitted_at=parse_iso(p["submitted_at"]) if p.get("submitted_at") else None,
        attempts_used=int(p.get("attempts_used") or 0), attempts_remaining=int(p.get("attempts_remaining") or 0),
        prospectus_status=str((d.get("prospectus") or {}).get("status")))


def submission_status(page: Page) -> SubmissionStatus:
    return parse_status(api_get(page, "/api/submissions/today/"))


ORDERS = "/api/portfolio/orders/"


@dataclass(frozen=True)
class PortalOrders:
    date: date
    orders: tuple[tuple[str, str, int], ...]       # (code, BUY or SELL, shares), sorted


def parse_orders(pages: list[dict]) -> PortalOrders:
    """Every page of `/api/portfolio/orders/` as read on 10/26 evening (tests/fixtures/portal/orders_20261026.json);
    ValueError when the pages do not add up to the platform's own count."""
    rows = [r for p in pages for r in p.get("results") or []]
    count = pages[0].get("count")
    if count is not None and int(count) != len(rows):
        raise ValueError(f"{ORDERS}: read {len(rows)} of {count} orders")
    return PortalOrders(date.fromisoformat(pages[0]["date"]),
                        tuple(sorted((str(r["code"]), str(r["side"]).upper(), int(r["shares"])) for r in rows)))


def _every_page(page: Page, path: str, limit: int = 20) -> list[dict]:
    pages = [api_get(page, path)]
    for _ in range(limit):
        nxt = pages[-1].get("next")
        if not nxt:
            break
        pages.append(api_get(page, path + nxt.split(path, 1)[-1]))
    return pages


def submitted_orders(page: Page) -> PortalOrders:
    """The orders shown under 每日數據 → 當日委託; with no parameters the platform answers for the coming trade date."""
    return parse_orders(_every_page(page, ORDERS))


TRADES = "/api/portfolio/trades/"


def parse_trades(pages: list[dict]) -> list[dict]:
    """Every page of `/api/portfolio/trades/` as read on 11/3 (tests/fixtures/portal/trades_20261103.json), one row per
    fill sorted by day, side and code; the price is the day's average traded price. ValueError when the pages do not
    add up to the platform's own count."""
    rows = [r for p in pages for r in p.get("results") or []]
    count = pages[0].get("count")
    if count is not None and int(count) != len(rows):
        raise ValueError(f"{TRADES}: read {len(rows)} of {count} fills")
    out = [{"trade_date": str(r["trade_date"]), "side": str(r["side"]).upper(), "code": str(r["code"]),
            "name": r.get("name"), "shares": int(r["shares"]), "price": float(r["price"]),
            "amount": r.get("amount"), "fee": r.get("fee"), "tax": r.get("tax"), "outcome": r.get("outcome")}
           for r in rows]
    return sorted(out, key=lambda r: (r["trade_date"], r["side"], r["code"]))


def portal_trades(page: Page) -> dict:
    """每日數據 → 當日交易 for every settled day (no parameters: the whole contest so far) and the platform's totals."""
    pages = _every_page(page, TRADES)
    return {"summary": pages[0].get("summary"), "corporate_actions": pages[0].get("corporate_actions"),
            "rows": parse_trades(pages)}


def _totals(rows) -> Counter:
    out = Counter()
    for code, side, shares in rows:
        out[(code, side)] += shares
    return out


def orders_diff(dplan: dict, listed: PortalOrders) -> list[str]:
    """Step ⑤ of the official guide (§4.3): one line for each ticker and side whose shares differ between the D-Plan
    and what the platform lists; empty when they agree."""
    mine = _totals((str(o["ticker"]), str(o["side"]).upper(), int(o["shares"])) for o in dplan.get("orders") or [])
    theirs = _totals(listed.orders)
    out = []
    for code, side in sorted(mine.keys() | theirs.keys()):
        m, t = mine.get((code, side)), theirs.get((code, side))
        if m == t:
            continue
        if m is None:
            out.append(f"{code} {side} {t:,} 股只在平台")
        elif t is None:
            out.append(f"{code} {side} {m:,} 股只在 D-Plan")
        else:
            out.append(f"{code} {side} 平台 {t:,} 股、D-Plan {m:,} 股")
    return out


def download_datapack(page: Page, inbox: Path, team_internal_id: str) -> Path:
    """Save `/api/data-pack/` as `DataPack_<id>_<trade_date>.json`; nothing is kept unless it loads as a DataPack."""
    r = page.evaluate(FETCH, "/api/data-pack/")
    if r["status"] in (401, 403):
        raise SessionExpired(f"/api/data-pack/: HTTP {r['status']}")
    if r["status"] != 200:
        raise RuntimeError(f"/api/data-pack/: HTTP {r['status']}")
    try:
        trade_date = json.loads(r["text"])["trade_date"]
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"/api/data-pack/ did not return a DataPack: {r['text'][:80]!r}") from e
    inbox = Path(inbox)
    inbox.mkdir(parents=True, exist_ok=True)
    target = inbox / f"DataPack_{team_internal_id}_{trade_date}.json"
    body = r["text"].encode("utf-8")
    if target.exists() and target.read_bytes() == body:
        return target
    part = target.with_suffix(".part")
    part.write_bytes(body)
    try:
        load_datapack(part)
    except Exception as e:
        part.unlink(missing_ok=True)
        raise ValueError(f"/api/data-pack/ returned an unreadable DataPack: {e}") from e
    part.replace(target)          # a later pack for the same day (after settlement) replaces the earlier one
    return target
