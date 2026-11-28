"""The synthetic world for offline daily-run tests: history, panel, revenue, ETF holdings, DataPacks, fetchers."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

import agent.run_daily as rd
from agent.config import load_paths, load_rules
from agent.features.history import History
from agent.ingest.flows import InstFlow
from agent.ingest.market import MarketDay
from agent.ingest.quotes import DailyQuote
from agent.ingest.snapshots import save_snapshot
from agent.journal import load_journal
from agent.portal.api import PortalOrders, SubmissionStatus
from agent.portal.upload import UploadResult
from agent.timeutil import TPE
from agent.universe import load_universe

FIX = Path(__file__).parent / "fixtures" / "datapack"
UNI = load_universe()
NOW = datetime(2026, 10, 26, 19, 35, tzinfo=TPE)


def business_days(end: date, n: int) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out[::-1]


def write_pack(tmp: Path, name: str, **changes) -> Path:
    d = json.loads((FIX / name).read_text(encoding="utf-8")) | changes
    p = tmp / "data" / "inbox" / f"DataPack_210_{d['trade_date']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return p


def make_world(tmp: Path, asof: date, last_prices: dict[str, float], etf_as_of: date):
    cfg = tmp / "paths.yaml"
    cfg.write_text(f"data_dir: {(tmp / 'data').as_posix()}\n", encoding="utf-8")
    paths = load_paths(cfg)
    days = business_days(asof, 300)
    rng = np.random.default_rng(11)
    closes = {}
    for i, c in enumerate(sorted(UNI)):
        path = np.cumprod(1 + rng.normal(0.0005, 0.02, len(days)))
        closes[c] = path / path[-1] * last_prices.get(c, 160.0 + (i % 40) * 10)
    frame = pd.DataFrame(closes, index=days)
    History(frame.copy(), frame.copy(), frame * 3e6).save(paths.history_dir / "prices")
    taiex = 20000 * np.cumprod(1 + rng.normal(0, 0.01, len(days)))
    pd.DataFrame({"TAIEX": taiex, "OTC": taiex / 60, "FOREIGN_NET": rng.normal(0, 1e10, len(days)),
                  "UP_RATIO": np.full(len(days), 0.5), "SOX": taiex / 4, "TWD": np.full(len(days), 32.0)},
                 index=days).to_csv(paths.history_dir / "market_panel.csv", index_label="date")
    months = [(2024 + (8 + k) // 12, (8 + k) % 12 + 1) for k in range(25)]
    rev = {c: [1000.0 * (1 + 0.02 * (i % 7)) ** k for k in range(25)] for i, c in enumerate(sorted(UNI))}
    out = pd.DataFrame(rev, index=[f"{y}-{m:02d}" for y, m in months])
    out.to_csv(paths.history_dir / "revenue.csv", index_label="ym")
    etf_rows = ["etf,as_of,ticker,weight"] + [f"{e},{etf_as_of},{9900 + k},0.05" for e in load_rules()["active_etfs"]
                                              for k in range(15)]
    (paths.inbox_dir / "active_etf_top15.csv").write_text("\n".join(etf_rows) + "\n", encoding="utf-8")
    return paths, frame, taiex


def fixture_fetchers(frame: pd.DataFrame, taiex, fail: set[str] = frozenset(), no_quote: set[str] = frozenset(),
                     intl: dict | None = None):
    def snap(store, key, day):
        return save_snapshot(store, key, f"https://fixture.test/{key}", key.split(".")[0],
                             datetime(day.year, day.month, day.day, 18, 30, tzinfo=TPE), b"{}")

    def guard(name):
        if name in fail:
            raise RuntimeError(f"{name} is down (fixture)")

    def quotes(day, store):
        guard("quotes")
        row = frame.loc[day]
        return ({c: DailyQuote(c, day, float(p), 1_000_000, float(p) * 1e6, 0.0) for c, p in row.items()
                 if c not in no_quote},
                [snap(store, "twse.stock_day_all", day), snap(store, "tpex.daily_close", day)])

    def flows(day, store):
        guard("flows")
        return ({c: InstFlow(c, day, 1000, 1000) for c in frame.columns},
                [snap(store, f"twse.t86.{day:%Y%m%d}", day), snap(store, f"tpex.insti.{day:%Y%m%d}", day)])

    def market(day, store):
        guard("market")
        return (MarketDay(day, float(taiex[-1]), 0.001, 500, 400, 1e9, float(taiex[-1] / 60)),
                [snap(store, f"twse.fmtqik.{day:%Y%m}", day), snap(store, f"twse.mi_index.{day:%Y%m%d}", day),
                 snap(store, f"twse.bfi82u.{day:%Y%m%d}", day), snap(store, "tpex.index", day)])

    def revenue(path, asof, months, store):
        guard("revenue")
        raw = pd.read_csv(path, index_col=0, converters={"ym": str})
        raw.columns = [str(c) for c in raw.columns]
        raw.index = pd.MultiIndex.from_tuples([tuple(int(x) for x in s.split("-")) for s in raw.index])
        return raw

    return rd.Fetchers(
        quotes=quotes, flows=flows, market=market,
        pe=lambda day, store: ({}, []), ex_rights=lambda a, b, store: ([], []), revenue=revenue,
        intl=lambda symbols, store, today: (dict(intl or {}), []), txf=lambda day, store, asof=None: (None, []),
        ftse=lambda store: (None, []))


def run_day1(tmp: Path, etf_as_of: date):
    """Day 1 (10/27) in a world whose history runs to 10/27, so the same world can serve day 2."""
    paths, frame, taiex = make_world(tmp, date(2026, 10, 27), {}, etf_as_of)
    write_pack(tmp, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    out = rd.run_prelim(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW)
    assert out.status == "ok", (out.issues, out.notes)
    return paths, frame, taiex


def write_day2_pack(tmp: Path, paths, frame: pd.DataFrame, extra: dict[str, tuple[int, float]]) -> Path:
    """The 10/28 pack after the day-1 plan filled: day-1 targets at the 10/27 close, cash 12% of the start."""
    held = load_journal(paths.memory_dir)[-1]["holdings"]
    rows = {c: (n, float(frame.loc[date(2026, 10, 27), c])) for c, n in held.items()} | extra
    cash = 1.2e8
    nav = cash + sum(n * p for n, p in rows.values())
    holdings = [{"code": c, "shares": n, "receivable_shares": 0, "close_price": p, "tradable_weight": round(n * p / nav, 6)}
                for c, (n, p) in sorted(rows.items())]
    account = {"cash": cash, "cash_ratio_tradable": round(cash / nav, 6), "nav_tradable": nav, "aum": nav,
               "receivable_cash": 0.0, "holdings_count": len(holdings)}
    return write_pack(tmp, "spec_3_1.json", team_id="TEAM_11291", account=account, holdings=holdings)


class FakeFlowPortal:
    """The portal as run_daily sees it (agent.portal.flow.Portal), without a browser."""

    def __init__(self, pack: Path | None = None, team_id: str = "TEAM_11291", trade_date: str | None = None,
                 fail: Exception | None = None, window_open: bool = True, trading_day: str | None = None,
                 dplan_status: str = "missing", verdicts: list[str] | None = None, ranking: dict | None = None,
                 listed: list[tuple[str, str, int]] | None = None, listed_day: str = "2026-10-27",
                 fills: dict | Exception | None = None):
        self.pack, self.team_id, self.trade_date, self.fail = pack, team_id, trade_date, fail
        self.listed, self.listed_day = listed, listed_day       # 當日委託; None: the orders cannot be read
        self.window_open, self.trading_day, self.dplan_status = window_open, trading_day, dplan_status
        self.verdicts = list(verdicts or [])
        self.board = ranking
        self.fills = fills                                       # 當日交易; an exception: they cannot be read
        self.attempts_used = 0
        self.submitted: list[tuple[Path, date]] = []

    def download(self, inbox: Path) -> Path:
        if self.pack is None:
            raise RuntimeError("no DataPack on the fake portal")
        d = json.loads(Path(self.pack).read_text(encoding="utf-8")) | {"team_id": self.team_id}
        if self.trade_date:
            d["trade_date"] = self.trade_date
        p = Path(inbox) / f"DataPack_210_{d['trade_date']}.json"
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return p

    def ranking(self) -> dict | None:
        return self.board

    def trades(self) -> dict:
        if isinstance(self.fills, Exception):
            raise self.fills
        return self.fills or {"summary": {}, "corporate_actions": {}, "rows": []}

    def status(self) -> SubmissionStatus:
        done = self.dplan_status != "missing"
        return SubmissionStatus(date(2026, 10, 27), True, self.window_open, "open" if self.window_open else "closed",
                                date.fromisoformat(self.trading_day) if self.trading_day else None, False, None,
                                self.dplan_status, datetime(2026, 10, 27, 19, 40, tzinfo=TPE) if done else None,
                                self.attempts_used, 25 - self.attempts_used, "submitted")

    def orders(self) -> PortalOrders:
        if self.listed is None:
            raise RuntimeError("the fake portal cannot list the orders")
        return PortalOrders(date.fromisoformat(self.listed_day), tuple(sorted(self.listed)))

    def submit(self, path: Path, trade_date: date, shots_dir: Path) -> UploadResult:
        if self.fail is not None:
            raise self.fail
        verdict = self.verdicts.pop(0) if self.verdicts else "passed"
        self.submitted.append((Path(path), trade_date))
        ok = verdict in ("passed", "warning")
        if ok:
            self.attempts_used += 1
            self.dplan_status = "submitted"
            self.listed = _orders_in(Path(path))           # the platform lists what was sent last
        return UploadResult(verdict, (verdict,), ok, self.status(), ())


def _orders_in(path: Path) -> list[tuple[str, str, int]]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    return [(o["ticker"], o["side"], o["shares"]) for o in doc.get("orders") or []]
