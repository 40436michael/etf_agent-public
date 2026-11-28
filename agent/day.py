"""The day's research, prepared once and shared by the program and LLM versions (Plan 2 Task 4): DataPack, data,
features, regime, baselines and facts; plus the D-Plan assembly both versions use.

Nothing here notifies: waiting states come back as a `RunOutcome`, and alerts are collected on the `DayContext`
for `run_daily` to send.
"""
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import yaml

from agent import trace
from agent.config import REPO_ROOT, Paths, load_rules, load_strategy
from agent.dplan.assemble import build_dplan, finalize_metadata, write_dplan
from agent.dplan.model import Fact, InferenceSpec, MarketViewSpec, PlanInputs, RunMeta, TickerPlan
from agent.dplan.templates import (REGIME_ZH, SIGNAL_ZH, off_list_inference, program_market_view, receivable_inference,
                                   stock_inference)
from agent.dplan.validate import self_check
from agent.features.baselines import Baseline, BaselineContext, build_baselines, last_days, lots_for_weights
from agent.features.day1 import day1_context, day1_invest_fraction, estimate_gap, rescale_to_invest
from agent.features.facts import (account_fact, asia_event_facts, build_sources, closed_weekdays, event_facts,
                                  event_window, market_facts, regime_fact, revenue_source, stock_fact)
from agent.features.factors import build_features
from agent.features.history import History, append_official_day
from agent.features.market_panel import PANEL_COLUMNS, append_market_day
from agent.features.rank import RankState, load_boards, previous_rank_mode, rank_overlay, rank_state
from agent.features.rebuild import load_rebuild_log, note_release, rebuild_allowed, rebuild_state
from agent.features.regime import RegimeResult, compute_regime
from agent.features.shortlist import day_shortlist, entry_prices, thesis_bench, thesis_broken
from agent.ingest.calls import fetch_calls, months_for
from agent.ingest.datapack import DataPack, find_latest_datapack, load_datapack
from agent.ingest.earnings import earnings_sue, filed_codes
from agent.ingest.etf_holdings import refresh_etf_csv
from agent.ingest.events import record_events
from agent.ingest.halts import fetch_halts
from agent.ingest.exrights import fetch_ex_rights
from agent.ingest.flows import fetch_inst_flows, parse_tpex_insti, parse_twse_t86
from agent.ingest.intl import DEFAULT_SYMBOLS, fetch_extended, fetch_ftse_tw_futures, fetch_intl, fetch_us_week
from agent.ingest.market import fetch_market_day, fetch_pe
from agent.ingest.news import fetch_news, fetch_theme_news, news_facts, theme_facts
from agent.ingest.notices import SOURCES as NOTICE_SOURCES, active_notices, fetch_notices
from agent.ingest.quotes import fetch_daily_quotes
from agent.ingest.revenue import update_revenue_panel
from agent.ingest.sbl import update_sbl_history
from agent.ingest.snapshots import latest_snapshot
from agent.ingest.taifex import fetch_txf
from agent.journal import drawdown, holding_days, load_journal, regime_state
from agent.risk.active_share import load_etf_tops
from agent.risk.gate import GateContext, run_gate
from agent.risk.simulate import lot_midpoint_weight
from agent.timeutil import now_tpe
from agent.universe import load_universe
from agent.version import code_version

NEIGHBOURS = {"risk_on": ["risk_on", "neutral"], "neutral": ["neutral", "risk_off", "risk_on"],
              "risk_off": ["risk_off", "neutral"]}
SRC = {"taiex": "twse.fmtqik", "breadth": "twse.mi_index", "foreign": "twse.bfi82u", "otc": "tpex.index",
       "intl": "vendor.yahoo_intl", "futures": "taifex.mis_quotes"}


@dataclass
class Fetchers:
    quotes: Callable
    flows: Callable
    market: Callable
    pe: Callable
    ex_rights: Callable
    revenue: Callable
    intl: Callable
    txf: Callable
    ftse: Callable
    etf: Callable = lambda path, etfs, store, today: []      # refreshes inbox/active_etf_top15.csv
    eps: Callable = lambda path, quarter, history, min_history, store: {}      # earnings-season SUE by code
    halts: Callable = lambda day, store: (set(), [])                          # stocks halted on the trade date
    calls: Callable = lambda months, store: ([], [])                          # MOPS earnings-call calendar
    notices: Callable = lambda key, store: ([], [])                           # one attention or disposition list
    news: Callable = lambda stocks, store, now, all_names: ({}, [])         # headlines of holdings and the shortlist
    us_week: Callable = lambda symbols, store, today: {}                     # two weeks of US closes (Saturday review)
    sbl: Callable = lambda path, days, store, codes: (pd.DataFrame(), [])    # SBL short sales by day (the sbl_short factor)
    extended: Callable = lambda symbols, store, now: ({}, [])                # after-hours quotes (the 07:30 morning)
    theme_news: Callable = lambda store, now: ({}, [])                       # NVIDIA and US-tech headlines


def default_fetchers(paths: Paths) -> Fetchers:
    return Fetchers(fetch_daily_quotes, fetch_inst_flows, fetch_market_day, fetch_pe, fetch_ex_rights,
                    update_revenue_panel, fetch_intl, fetch_txf, fetch_ftse_tw_futures, refresh_etf_csv, earnings_sue,
                    fetch_halts, fetch_calls, fetch_notices, fetch_news, fetch_us_week, update_sbl_history,
                    fetch_extended, fetch_theme_news)


@dataclass(frozen=True)
class RunOutcome:
    status: str
    dplan_path: Path | None
    issues: list[str]
    notes: list[str]
    trade_date: date | None = None


@dataclass
class DayContext:
    dp: DataPack
    trade_date: date
    asof: date
    mode: str
    strategy: dict
    rules: dict
    universe: dict
    history: History
    panel: pd.DataFrame
    feats: dict
    prev_close: dict[str, float]
    regime: RegimeResult
    changed: bool
    tops: list
    etf_notes: list[str]
    fail_closed: bool
    hdays: dict[str, int]
    ctx: BaselineContext
    baselines: dict[str, Baseline]
    day1: tuple[float, float, float]
    facts: dict[str, Fact]
    sources: dict
    snaps: list
    notes: list[str]
    journal: list[dict]
    intl: dict
    txf: object
    market_day: object
    flows: list[dict]
    run_dir: Path
    now: datetime
    alerts: list[tuple[str, str, str]] = field(default_factory=list)
    rank: RankState | None = None
    notices: dict = field(default_factory=dict)       # code → attention and disposition notices (holding flags)
    crash_5d: float | None = None                     # the TAIEX's 5-day return when at or below the review line


@dataclass(frozen=True)
class VersionResult:
    status: str                       # ok, failed
    path: Path | None
    doc: dict | None
    issues: list[str]
    regime_used: str
    target_shares: dict[str, int]
    target_weights: dict[str, float]
    version: str                      # program, hold, llm
    gate_log: dict = field(default_factory=dict)


def _read_panel(path: Path) -> pd.DataFrame:
    p = pd.read_csv(path, index_col=0, converters={"date": str})
    p.index = [date.fromisoformat(x) for x in p.index]
    return p


def _read_revenue(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    raw = pd.read_csv(path, index_col=0, converters={"ym": str})
    raw.columns = [str(c) for c in raw.columns]
    raw.index = pd.MultiIndex.from_tuples([tuple(int(x) for x in s.split("-")) for s in raw.index],
                                          names=["year", "month"])
    return raw


def _try(label: str, notes: list[str], fn, *args, default=None):
    try:
        with trace.span(label):
            return fn(*args)
    except Exception as e:  # one source failing must not stop the run (design §5.1)
        notes.append(f"{label}資料缺漏：{type(e).__name__}: {e}"[:200])
        return default


def _flows(paths: Paths, days: list[date], fetchers: Fetchers, notes: list[str], snaps: list) -> list[dict]:
    """One dict per day, empty for a day that could not be had, so the last three are the last three trading days
    (the thesis's three days of net selling)."""
    out = []
    for d in days:
        parsed = None
        s1 = latest_snapshot(paths.snapshots_dir, f"twse.t86.{d:%Y%m%d}")
        s2 = latest_snapshot(paths.snapshots_dir, f"tpex.insti.{d:%Y%m%d}")
        if s1 and s2:
            try:
                parsed = parse_tpex_insti(s2.path.read_bytes(), d) | parse_twse_t86(s1.path.read_bytes(), d)
                snaps += [s1, s2]                    # stored earlier, still the source of today's numbers
            except Exception:
                parsed = None
        if parsed is None:
            got = _try(f"法人 {d}", notes, fetchers.flows, d, paths.snapshots_dir)
            if got:
                parsed, new = got
                snaps += new
        out.append(parsed or {})
    return out


def _latest_session(trade_date: date, last: date, fetchers: Fetchers, store: Path) -> tuple[date, tuple] | None:
    """Day 1's DataPack has no as-of day and the panel stops at the last run (10/22, before the 10/23 typhoon), so
    the as-of day is the newest weekday after it whose official closes exist; with its quotes."""
    d = trade_date - timedelta(days=1)
    while d > last:
        if d.weekday() < 5:
            try:
                return d, fetchers.quotes(d, store)
            except Exception:              # not traded (closure) or not published yet
                pass
        d -= timedelta(days=1)
    return None


def _merge_market_row(panel: pd.DataFrame, new: pd.DataFrame, day: date, newest: bool = False) -> pd.DataFrame:
    """Append the day; a value already there stays, and the new row only fills gaps. SOX and TWD are the latest quotes
    at run time, so a later run of the same day would write a newer close over the day's (10/22 held 10/26's SOX).
    `newest` (the morning, which saves nothing) lets the fresh quotes win instead."""
    if day in panel.index:
        row = new.loc[day]
        for c in PANEL_COLUMNS:
            if pd.isna(row[c]) or (not newest and pd.notna(panel.at[day, c])):
                new.at[day, c] = panel.at[day, c]
    return new


def tradable_prices(feats: dict, dp: DataPack, history: History, asof: date, universe: dict) -> dict[str, float]:
    """Closes that orders may be computed from: the exchange's close for stocks that traded on the as-of day and
    whose DataPack row has a close (a suspended or unpriced holding stays as it is, design §5.4), plus the
    DataPack's close for holdings outside the stock list, which are sold."""
    traded: set[str] = set()
    if asof in history.close.index:
        row = history.close.loc[asof]
        traded = {c for c in row.index if pd.notna(row[c])}
    unpriced = {h.code for h in dp.holdings or () if h.close_price is None}
    out = {c: f.prev_close for c, f in feats.items() if f.prev_close and c in traded and c not in unpriced}
    return out | {c: p for c, p in dp.prices_from_pack.items() if c not in universe}


def _action(cur: int, tgt: int) -> str:
    if tgt == cur:
        return "HOLD"
    if tgt > cur:
        return "BUY" if cur == 0 else "ADD"
    return "SELL_ALL" if tgt == 0 else "TRIM"


def prepare_day(trade_date: date | None, paths: Paths, fetchers: Fetchers, now: datetime, mode: str = "prelim",
                gap_override: float | None = None, ranking: dict | None = None,
                rank_mode: str | None = None) -> DayContext | RunOutcome:
    """`ranking` is the portal's board for the evening's rank rule (§6.5); the morning passes last night's `rank_mode`."""
    S, R, U = load_strategy(), load_rules(), load_universe()
    notes: list[str] = []
    alerts: list[tuple[str, str, str]] = []
    pack_path = find_latest_datapack(paths.inbox_dir, trade_date, after=None if trade_date else now.date())
    if pack_path is None:
        return RunOutcome("waiting_datapack", None, [],
                          [f"inbox 裡沒有 {trade_date or '最新'} 的資料包，請從後台下載後放進 {paths.inbox_dir}"], trade_date)
    dp = load_datapack(pack_path)
    trade_date = dp.trade_date
    if not dp.settled:
        return RunOutcome("waiting_settlement", None, [],
                          [f"{trade_date} 的資料包還沒有前一日結算（missing={list(dp.missing)}），不送任何版本"], trade_date)
    if dp.void_reasons:
        alerts.append(("前一日委託作廢", f"void_reasons = {list(dp.void_reasons)}", "warning"))
    fails = [i for i in dp.incidents if i.get("status") == "fail" and str(i.get("date")) == str(dp.as_of_date)]
    if fails:
        alerts.append(("新的違規紀錄", "; ".join(f"{i.get('check_code')}: {i.get('message')}" for i in fails), "warning"))

    store = paths.snapshots_dir
    panel = _read_panel(paths.history_dir / "market_panel.csv")
    asof = dp.as_of_date or max(d for d in panel.index if d < trade_date)
    history = History.load(paths.history_dir / "prices")
    snaps: list = []

    trace.mark("報價")
    session = _latest_session(trade_date, asof, fetchers, store) if dp.as_of_date is None else None
    if session:
        asof = session[0]
    try:
        quotes, s = session[1] if session else fetchers.quotes(asof, store)
        snaps += s
    except Exception as e:                   # prices are the one input with no substitute, unless already stored
        if asof not in history.close.index:
            raise
        quotes = None
        notes.append(f"收盤價沿用既有資料（{asof}）：{type(e).__name__}: {e}"[:200])
        snaps += [x for x in (latest_snapshot(store, "twse.stock_day_all"), latest_snapshot(store, "tpex.daily_close"))
                  if x is not None and x.content_as_of.date() == asof]
    ex_rights, s = _try("除權息", notes, fetchers.ex_rights, asof - timedelta(days=365), asof, store, default=([], []))
    snaps += s
    if quotes is not None:
        notes += append_official_day(history, asof, quotes, ex_rights)
    intl, s = _try("國際行情", notes, fetchers.intl, DEFAULT_SYMBOLS, store, now.date(), default=({}, []))
    snaps += s
    market = _try("大盤", notes, fetchers.market, asof, store)
    market_day = None
    if market:
        market_day, s = market
        snaps += s
    panel = _merge_market_row(panel, append_market_day(panel, market_day, intl.get("^SOX"), intl.get("TWD=X"), asof),
                              asof, newest=mode == "final")
    txf, s = _try("期貨夜盤", notes, fetchers.txf, trade_date, store, asof, default=(None, []))
    snaps += s
    ftse, s = _try("富台期貨", notes, fetchers.ftse, store, default=(None, []))
    snaps += s
    pe, s = _try("本益比", notes, fetchers.pe, asof, store, default=({}, []))
    snaps += s
    revenue = _try("營收", notes, fetchers.revenue, paths.history_dir / "revenue.csv", asof, S["revenue_months"], store)
    if revenue is None:
        revenue = _read_revenue(paths.history_dir / "revenue.csv")
        notes.append("營收沿用既有資料" if not revenue.empty else "營收缺值")
    snaps += [x for page in ("sii0", "sii1", "otc0", "otc1")
              if (x := latest_snapshot(store, f"mops.revenue.{page}")) is not None]
    flow_days = [d for d in panel.index if d <= asof][-S["flow"]["window"]:]
    flows = _flows(paths, flow_days, fetchers, notes, snaps)
    flow_got = {next(iter(f.values())).day for f in flows if f}
    if asof not in flow_got:
        alerts.append(("法人資料缺漏", f"{asof} 的三大法人買賣超抓不到；投信、外資因子只用到 {len(flow_got)} / "
                       f"{len(flow_days)} 天", "warning"))

    nav = dp.account.nav_tradable
    held = set(dp.tradable_shares)
    ai = {c for c, s_ in U.items() if s_.is_ai}
    catalysts = yaml.safe_load((REPO_ROOT / "config" / "catalysts.yaml").read_text(encoding="utf-8"))["catalysts"] or []
    es = S["earnings_surprise"]
    eps_path = paths.history_dir / "eps_ytd.csv"
    eps, filed = {}, set()
    # Fetched (and filings recorded) from fetch_from; the factor weighs something only from `from`.
    if min(date.fromisoformat(str(es[k])) for k in ("from", "fetch_from") if k in es) <= asof \
            <= date.fromisoformat(str(es["to"])):
        eps = _try("季報 EPS", notes, fetchers.eps, eps_path, es["quarter"], es["history"], es["min_history"], store,
                   default={})
        filed = _try("季報申報", notes, filed_codes, eps_path, es["quarter"], default=set())
    # SBL short sales (factor sbl_short, 5% from 11/2): the packet never shows the factor, so its gaps stay out of
    # `notes` (the packet's gap list) and go to sbl.json with the scores; a stock without data scores z 0
    sbl_days = [d for d in panel.index if d < asof][-S["sbl"]["window"]:]
    sbl_notes: list[str] = []
    sbl, more = _try("借券賣出", sbl_notes, fetchers.sbl, paths.history_dir / "sbl_short.csv", sbl_days, store, set(U),
                     default=(None, []))
    sbl_notes += more
    feats = build_features(U, history, panel["TAIEX"], revenue, flows, pe, ex_rights, catalysts, nav, asof, S, ai - held,
                           eps_sue=eps, sbl=sbl)
    prev_close = tradable_prices(feats, dp, history, asof, U)

    # A morning run (or a second evening run) must not take this trade date's own records for the day before.
    journal = [r for r in load_journal(paths.memory_dir) if str(r.get("trade_date", "")) < str(trade_date)]
    prev, since_change, last_dir = regime_state(journal)
    regime = compute_regime(panel, asof, prev, since_change, last_dir, S["regime_score"])
    changed = prev is not None and regime.suggested != prev
    if regime.missing:              # 11/1: an empty TPEx file left OTC out and nothing said so
        alerts.append(("盤勢訊號缺資料", f"{'、'.join(SIGNAL_ZH[k] for k in regime.missing)} 沒有 {asof} 的資料，計 0；"
                       f"總分 {regime.score:+d}，建議{REGIME_ZH[regime.suggested]}", "warning"))

    etf_file = paths.inbox_dir / "active_etf_top15.csv"
    notes += _try("主動 ETF 持股", notes, fetchers.etf, etf_file, R["active_etfs"], store, asof, default=[])
    tops, etf_notes = load_etf_tops(etf_file, asof, R["active_etfs"], S["active_share"]["max_age_days"],
                                    list(panel.index)) \
        if etf_file.exists() else ([], ["沒有主動 ETF 持股檔 active_etf_top15.csv"])
    fail_closed = bool(etf_notes) and not dp.is_day1
    if etf_notes:
        notes += etf_notes[:5]
        alerts.append(("主動 ETF 持股不完整",
                       f"{len(etf_notes)} 檔缺漏或過期" + ("；今天不開新部位" if fail_closed else "；第一天照常產出"), "warning"))

    hdays = holding_days(journal, held, trade_date, R["trading_days"])
    days = [date.fromisoformat(str(d)) for d in R["trading_days"]]
    rank = RankState(rank_mode, None, None, None, None, sum(1 for d in days if d >= trade_date), "沿用前一晚的名次狀態") \
        if rank_mode else rank_state(ranking, load_boards(paths.runs_dir / "ranking"), days, trade_date, S["rank_rule"],
                                     dp.as_of_date, prev_mode=previous_rank_mode(journal))
    S = rank_overlay(S, rank.mode)
    if rank.note and rank.mode != "off":
        notes.append(f"名次規則：{rank.note}")
    halted, _ = _try("停止交易", notes, fetchers.halts, trade_date, store, default=(set(), []))
    halted = frozenset(c for c in halted if c in U or c in held)
    if halted & held:
        alerts.append(("持股停止交易", f"{trade_date} 停止交易：{'、'.join(sorted(halted & held))}；當天維持持股、不下單",
                       "warning"))
    window = event_window(asof, trade_date, days)
    calls, s = _try("法說會", notes, fetchers.calls, months_for(*window), store, default=([], []))
    snaps += s
    listed_notices: list = []
    for key in NOTICE_SOURCES:
        got, s = _try(f"注意與處置股（{key}）", notes, fetchers.notices, key, store, default=([], []))
        listed_notices += got
        snaps += s
    notices = {c: ns for c, ns in active_notices(listed_notices, asof, trade_date).items() if c in U}
    year, season = es["quarter"]
    _try("事件紀錄", notes, record_events, paths.history_dir / "events.csv",
         [{"kind": "call", "code": c.code, "date": c.start, "end": c.end, "time": c.time} for c in calls if c.code in U]
         + [{"kind": "filing", "code": c, "detail": f"{year}Q{season}"} for c in sorted(filed & set(U))], now)
    # every listed name, held or not: the revenue and 60-day-line tests need no entry price, and a name the program
    # would sell the day after buying it is not bought (11/4 real-data acceptance: the rebuild sold the broken
    # holdings and bought names that broke as soon as they were held — the next day undid both)
    broken = thesis_broken(held | set(U), feats, flows, entry_prices(journal, history, held),
                           thesis_bench(feats, U, taiex_ret20(panel, asof), S["tsmc_code"]))
    used_on = tuple(S["rank_rule"]["lag"]["rebuild"].get("used_on_void") or ())
    note_release(paths.memory_dir, load_rebuild_log(paths.memory_dir), dp.as_of_date, dp.prev_outcome, now,
                 dp.void_reasons, used_on)            # whatever today's mode: a voided rebuild is settled once (review G)
    rebuild = (rank.mode == "lag" and not dp.is_day1 and _rebuild_allowed(paths, S, trade_date, dp)
               and not fail_closed                     # no big bet on a day the active ETF data is missing
               and not last_days(trade_date, R, S))    # 11/27 only makes compliance trades
    crash = crash_5d(panel, asof, S["rank_rule"]["lag"]["crash_review_5d"])
    if crash is not None:           # 11/3 offense §3.6: a review, never a trade — in the lag mode the book stays as it is
        alerts.append((f"大盤一週跌 {-crash:.1%}", "落後模式維持進攻結構、不拉高現金；請看 Claude 對核心股的逐檔檢查",
                       "warning"))
    ctx = BaselineContext(dp, prev_close, feats, U, S, R, hdays, broken, tops, trade_date, dp.is_day1, changed,
                          fail_closed, drawdown(journal, dp.account.aum), halted=halted, rebuild=rebuild)
    if dp.is_day1:
        ctx = day1_context(ctx)
    baselines = build_baselines(ctx)
    listed = set(day_shortlist(feats, U, baselines[regime.suggested], held, unbuyable(ctx), S).all)
    wanted = sorted((held | listed) & set(U))
    heads, s = _try("新聞", notes, fetchers.news, {c: U[c].name for c in wanted}, store, now,
                    [s_.name for s_ in U.values()], default=({}, []))
    snaps += s
    themes, s = _try("主題新聞", notes, fetchers.theme_news, store, now, default=({}, []))
    snaps += s
    if 0 < len(heads) < len(wanted):
        notes.append(f"新聞：{len(wanted) - len(heads)} / {len(wanted)} 檔抓不到")
    gap = gap_override if gap_override is not None else (estimate_gap(ftse, asof, txf) if dp.is_day1 else None)
    day1 = day1_invest_fraction(gap, S["day1"])

    run_dir = paths.runs_dir / str(trade_date) / mode
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "regime.json").write_text(json.dumps(asdict(regime), ensure_ascii=False, indent=1), encoding="utf-8")
    (run_dir / "sbl.json").write_text(json.dumps(
        {"window": [str(sbl_days[0]), str(sbl_days[-1])] if sbl_days else None,
         "stored_days": sum(1 for d in sbl_days if sbl is not None and d in sbl.index), "notes": sbl_notes,
         "ratio_and_z": {c: [round(feats[c].raw["sbl_short"], 5), round(feats[c].z["sbl_short"], 3)]
                         for c in sorted(ai) if feats[c].raw.get("sbl_short") is not None}},
        ensure_ascii=False, indent=1), encoding="utf-8")
    _write_baselines(run_dir / "baselines.json", baselines)

    sources = build_sources(snaps, dp, R)
    facts = {"acct": account_fact(dp)}
    if market_day:
        facts |= market_facts(market_day, intl, txf, SRC)
        if rf := regime_fact(regime.raw, asof, SRC, set(sources)):
            facts[rf.key] = rf
    facts |= event_facts(calls, notices, {c: s_.name for c, s_ in U.items()}, held, listed, window,
                         closed_weekdays(asof, trade_date))
    facts |= news_facts(heads, {c: s_.name for c, s_ in U.items()}, held)
    facts |= theme_facts(themes)
    asia, asia_sources = asia_event_facts(S.get("asia_events") or {}, window, now)
    facts |= asia
    sources |= asia_sources
    facts = {k: v for k, v in facts.items() if all(s_ in sources for s_ in v.source_keys)}
    return DayContext(dp, trade_date, asof, mode, S, R, U, history, panel, feats, prev_close, regime, changed, tops,
                      etf_notes, fail_closed, hdays, ctx, baselines, day1, facts, sources, snaps, notes, journal, intl,
                      txf, market_day, flows, run_dir, now, alerts, rank, notices, crash)


def crash_5d(panel: pd.DataFrame, asof: date, line: float) -> float | None:
    """The TAIEX's return over the five trading days to `asof` when it is at or below `line`; None otherwise, and when
    the as-of close or the one five rows back is missing."""
    s = panel["TAIEX"].dropna() if "TAIEX" in panel else pd.Series(dtype=float)
    days = [d for d in s.index if d <= asof]
    if len(days) < 6 or days[-1] != asof:
        return None
    r = float(s.loc[asof] / s.loc[days[-6]] - 1)
    return r if r <= line else None


def unbuyable(ctx: BaselineContext) -> frozenset[str]:
    """Names the shortlist leaves out: excluded, halted, without today's close (an order needs it), or not held and
    failing a thesis test."""
    return (ctx.exclude | ctx.halted | frozenset(set(ctx.universe) - set(ctx.prev_close))
            | frozenset(ctx.thesis_broken - set(ctx.dp.tradable_shares)))


def taiex_ret20(panel: pd.DataFrame, asof: date) -> float | None:
    """The TAIEX's 20-day return up to the as-of day: the relative-strength test of a broken thesis. None without the
    as-of close, or the stocks' as-of returns would be held against the day before's index."""
    taiex = panel["TAIEX"].dropna()
    taiex = taiex[[d <= asof for d in taiex.index]]
    return float(taiex.iloc[-1] / taiex.iloc[-21] - 1) if len(taiex) > 20 and taiex.index[-1] == asof else None


def gate_context(day: DayContext, regime: str, band: tuple[float, float] | None,
                 compliance: frozenset[str]) -> GateContext:
    return GateContext(day.dp, day.prev_close, day.feats, day.universe, day.ctx.strategy, day.rules, regime,
                       day.regime.suggested, day.hdays, day.ctx.thesis_broken, day.tops, day.trade_date,
                       day.dp.is_day1, day.changed, band, compliance, day.ctx.halted, day.ctx.rebuild)


def _write_baselines(path: Path, baselines: dict[str, Baseline]) -> None:
    path.write_text(json.dumps(
        {r: {"target_shares": b.target_shares, "weights": {c: round(w, 5) for c, w in b.weights.items()},
             "roles": b.roles, "est_cash": round(b.est_cash_ratio, 5), "beta": round(b.beta, 4),
             "high_beta": round(b.high_beta_weight, 4), "defensive": round(b.defensive_weight, 4),
             "ai": round(b.ai_weight, 4), "notes": list(b.notes)} for r, b in baselines.items()},
        ensure_ascii=False, indent=1), encoding="utf-8")


def _rebuild_allowed(paths: Paths, S: dict, trade_date: date, dp: DataPack) -> bool:
    """The lag mode's one-time rebuild (11/3 offense §3.2), from the reservation log as it stands after this
    DataPack's release (prepare_day records it first)."""
    cfg = S["rank_rule"]["lag"]["rebuild"]
    rearm = cfg.get("rearm")
    return rebuild_allowed(rebuild_state(load_rebuild_log(paths.memory_dir), trade_date, dp.as_of_date, dp.prev_outcome,
                                         date.fromisoformat(str(rearm)) if rearm else None, dp.void_reasons,
                                         tuple(cfg.get("used_on_void") or ())))


def without_rebuild(day: DayContext, why: str = "重建版本沒通過閘門") -> DayContext:
    """The same day with the rebuild off: when the rebuild version fails the gate, an ordinary lag version is built
    and checked in full instead, and the allowance is not spent. The rebuild's baselines stay on disk beside the
    ordinary ones."""
    ctx = replace(day.ctx, rebuild=False)
    baselines = build_baselines(ctx)
    path = day.run_dir / "baselines.json"
    if path.exists():
        path.replace(day.run_dir / "baselines_rebuild.json")
    _write_baselines(path, baselines)
    return replace(day, ctx=ctx, baselines=baselines, notes=day.notes + [f"{why}，改用一般的落後版本"])


def stock_fact_for(day: DayContext, code: str) -> Fact:
    """`stk.<code>`: the stock's numbers, citing its market's price page, flows and revenue page when used."""
    info, f = day.universe[code], day.feats[code]
    price_key = "twse.stock_day_all" if info.market == "twse" else "tpex.daily_close"
    flow_key = "twse.t86" if info.market == "twse" else "tpex.insti"
    keys = [price_key] + ([flow_key] if f.raw.get("flow_trust") is not None else []) + \
           ([revenue_source(info)] if f.raw.get("yoy3m") is not None else [])
    return stock_fact(f, info, tuple(k for k in keys if k in day.sources))


def assemble_version(day: DayContext, used: str, baseline: Baseline, target: dict[str, int],
                     market_view: MarketViewSpec, meta: RunMeta, out_dir: Path, *, version: str,
                     extra_inferences: dict[str, InferenceSpec] | None = None,
                     ticker_inferences: dict[str, tuple[str, ...]] | None = None,
                     gate_log: dict | None = None) -> VersionResult:
    dp, U, feats, prev_close = day.dp, day.universe, day.feats, day.prev_close
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    nav = dp.account.nav_tradable
    facts = dict(day.facts)
    current = dp.tradable_shares
    codes = sorted(set(target) | {h.code for h in dp.holdings})
    plans: dict[str, TickerPlan] = {}
    inferences = dict(extra_inferences or {})
    ticker_inferences = ticker_inferences or {}
    receivable = set(dp.receivable_only)
    if receivable:
        inferences["inf.receivable"] = receivable_inference(tuple(sorted(receivable)))
    off_list = sorted(c for c in codes if c not in U and c not in receivable)
    if off_list:
        inferences["inf.off_list"] = off_list_inference(tuple(off_list))
    for c in codes:
        if c in receivable:
            plans[c] = TickerPlan(c, 0, ("inf.receivable",))
            continue
        if c in off_list:
            plans[c] = TickerPlan(c, target.get(c, 0) if c in prev_close else current.get(c, 0), ("inf.off_list",))
            continue
        cur, tgt = current.get(c, 0), target.get(c, 0)
        if c not in prev_close:
            tgt = cur
        facts[f"stk.{c}"] = stock_fact_for(day, c)
        if c in ticker_inferences:
            plans[c] = TickerPlan(c, tgt, ticker_inferences[c])
            continue
        price = prev_close.get(c, 0.0)
        inferences[f"inf.{c}"] = stock_inference(c, U[c], feats[c], baseline.ranks.get(c), baseline.roles.get(c, "tail"),
                                                 round(lot_midpoint_weight(tgt // 1000, price, nav), 8),
                                                 _action(cur, tgt), f"stk.{c}", filled_weight=tgt * price / nav)
        plans[c] = TickerPlan(c, tgt, (f"inf.{c}",))
    cited = {k for i in inferences.values() for k in i.fact_keys} | set(market_view.fact_keys)
    for k in sorted(cited - set(facts)):
        if k.startswith("stk.") and k[4:] in U:
            facts[k] = stock_fact_for(day, k[4:])
    plan_prices = {c: prev_close[c] for c in codes if c in prev_close}
    doc = build_dplan(PlanInputs(dp, plan_prices, plans, facts, day.sources, inferences, market_view, meta,
                                 day.strategy["cash_band_halfwidth"]), day.rules)
    finalize_metadata(doc, max(day.now, now_tpe()))
    path = write_dplan(doc, out_dir)
    issues = [f"{i.code}: {i.message}" for i in self_check(doc, dp, plan_prices, U, day.rules,
                                                          day.ctx.strategy["regimes"][used]["ai_min"], path)]
    (out_dir / "facts.json").write_text(json.dumps({k: {"statement": v.statement, "values": v.values,
                                                        "sources": list(v.source_keys)} for k, v in facts.items()},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "snapshots.json").write_text(json.dumps([{"key": s_.key, "url": s_.url, "sha256": s_.sha256}
                                                       for s_ in day.snaps], ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    final = {c: p.target_shares for c, p in plans.items() if p.target_shares > 0}
    price = dp.prices_from_pack | prev_close
    weights = {c: n * price.get(c, 0.0) / nav for c, n in final.items()}
    return VersionResult("failed" if issues else "ok", path, doc, issues, used, final, weights, version,
                         gate_log or {})


def program_version(day: DayContext) -> VersionResult:
    """Plan 1's program version: the suggested regime's baseline, its neighbours if the gate rejects it, and the
    hold version as the last resort on a regular day."""
    dp = day.dp
    f, f_lo, f_hi = day.day1
    gate_log: dict[str, list[dict]] = {}
    chosen = None
    for reg in NEIGHBOURS[day.regime.suggested]:
        b = day.baselines[reg]
        target, band = dict(b.target_shares), None
        if dp.is_day1:
            target = lots_for_weights(day.ctx, rescale_to_invest(b.weights, f))
            band = (1 - f_hi, 1 - f_lo)
        errs = run_gate(gate_context(day, reg, band, b.compliance), target)
        gate_log[reg] = [asdict(e) for e in errs]
        if not errs:
            chosen = (reg, b, target)
            break
    (day.run_dir / "gate.json").write_text(json.dumps(gate_log, ensure_ascii=False, indent=1, default=str),
                                           encoding="utf-8")
    version = "program"
    if chosen is None:
        first = next(iter(gate_log.values()))
        msg = "; ".join(f"{e['code']} {e['path']}" for e in first[:5])
        if dp.is_day1:
            return VersionResult("failed", None, None, [msg], day.regime.suggested, {}, {}, version, gate_log)
        # The program version must always be submittable (design §3): a missed day is a strike, while holding
        # yesterday's portfolio is what a void day does anyway. Only compliance trades go out; C1–C8 still apply.
        b = day.baselines[day.regime.suggested]
        chosen = (day.regime.suggested, b,
                  dict(dp.tradable_shares) | {c: b.target_shares.get(c, 0) for c in b.compliance})
        version = "hold"
        day.notes.append(f"三種盤勢的組合都沒通過閘門（{msg}），改送續抱版：只做合規性交易")
        day.alerts.append(("改送續抱版", f"閘門：{msg}；只做被動超限減碼與清單外出清，請檢查", "warning"))
    used, b, target = chosen
    if used != day.regime.suggested:
        day.notes.append(f"建議盤勢 {day.regime.suggested} 沒有通過閘門，改用 {used}")
    mkt_keys = tuple(k for k in day.facts if k.startswith("mkt.")) or ("acct",)
    market_view = program_market_view(day.regime, used, day.ctx.strategy["regimes"][used]["stance"], mkt_keys)
    meta = RunMeta("other", f"factor-baseline-{day.strategy['version']}", day.now,
                   code_version(REPO_ROOT, day.run_dir / "code.diff"))
    return assemble_version(day, used, b, target, market_view, meta, day.run_dir, version=version, gate_log=gate_log)


def save_state(day: DayContext, paths: Paths) -> None:
    day.history.save(paths.history_dir / "prices")
    day.panel.to_csv(paths.history_dir / "market_panel.csv", index_label="date")
