"""What Claude may choose from and must answer to (design §5.2): shortlists, holding flags, constraint tables.

Holding flags follow the program-decidable rules of §6.4 as Plan 2 pins them (deviation 4): a standardized revenue
surprise below −1; below the 60-day line with three straight days of net selling by trusts plus foreigners while
lagging over 20 days; or 15% under the entry price while lagging over 20 days. An AI name other than TSMC lags its AI
peers' median, any other name the TAIEX (2026-11-11 lag-anchor stability design §3.1).
"""
from dataclasses import dataclass
from statistics import median

from agent.config import load_rules
from agent.features.baselines import DEFENSIVE_GROUPS
from agent.features.history import History
from agent.risk.active_share import EtfTop, active_share, check_active_share, our_top15

AI_SHORTLIST = 30
DEFENSIVE_SHORTLIST = 10
SUE_BROKEN = -1.0
SELL_DAYS = 3
DRAWDOWN_BROKEN = -0.15
SOLD_MEMORY_DAYS = 5             # a name sold this many trade dates ago still has its entry price for the drawdown test
KIND_ORDER = ("thesis_broken", "near_cap", "min_hold_sell_signal", "active_share_driver", "no_price", "attention",
              "disposition")


@dataclass(frozen=True)
class Shortlist:
    ai: tuple[str, ...]
    defensive: tuple[str, ...]
    held: tuple[str, ...]

    @property
    def all(self) -> tuple[str, ...]:
        return tuple(sorted(set(self.ai) | set(self.defensive) | set(self.held)))


@dataclass(frozen=True)
class HoldingFlag:
    ticker: str
    kind: str
    detail: str


@dataclass(frozen=True)
class ConstraintRow:
    ticker: str
    hard_cap: float
    add_cap: float
    vol_cap: float | None
    weight_now: float
    room: float
    lot_pct_nav: float | None
    adv20_100m: float | None
    theme_group: str
    high_beta: bool


def build_shortlist(feats: dict, universe: dict, ranked: list[str], held: set[str], exclude: frozenset[str],
                    strategy: dict) -> Shortlist:
    """AI names in ranking order that pass the buy filters and the 1億 liquidity floor; the baselines' defensive
    pool with the lowest one-year betas; current holdings."""
    any_min = strategy["liquidity"]["any_min_ntd"]
    max_limit_up = strategy["filters"]["no_new_buy_limit_up_days_5d"]
    ai = []
    for c in ranked:
        f = feats.get(c)
        if len(ai) == AI_SHORTLIST:
            break
        if f is None or c in exclude or (f.adv20 or 0.0) < any_min:
            continue
        if c not in held and f.limit_up_days_5 >= max_limit_up:
            continue
        ai.append(c)
    pool = [c for c, info in universe.items()
            if not info.is_ai and c not in exclude and (f := feats.get(c)) is not None and f.prev_close is not None
            and f.beta_1y_raw is not None and (f.adv20 or 0.0) >= any_min
            and (info.theme_group in DEFENSIVE_GROUPS or f.beta_1y_raw <= strategy["defensive_beta_max"])]
    defensive = sorted(pool, key=lambda c: (feats[c].beta_1y_raw, c))[:DEFENSIVE_SHORTLIST]
    return Shortlist(tuple(ai), tuple(defensive), tuple(sorted(held)))


def day_shortlist(feats: dict, universe: dict, baseline, held: set[str], exclude: frozenset[str],
                  strategy: dict) -> Shortlist:
    """The shortlist from a baseline's ranking (the packet uses the suggested regime's)."""
    ranked = sorted(baseline.ranks, key=lambda c: (baseline.ranks[c], c))
    return build_shortlist(feats, universe, ranked, held, exclude, strategy)


def entry_prices(journal: list[dict], history: History, held: set[str]) -> dict[str, float]:
    """The close on each holding's `holdings_since` day (or the first close after it), and on the start of each name
    the journal held in its last SOLD_MEMORY_DAYS trade dates: the drawdown test keeps a name it sold out while the
    name stays down (11/4 acceptance: 2360, sold as broken, was not held the next day, so not tested, and was bought
    back). A start before the history (run_daily's LONG_HELD, a holding the last record did not have) has no entry
    price: the first close on file is a year old."""
    ok = [r for r in journal if r.get("status") == "ok"]
    latest = ok[-1].get("holdings_since", {}) if ok else {}
    starts = {c: latest[c] for c in held if c in latest}
    dates: list = []
    for r in reversed(ok):
        if r.get("trade_date") not in dates or r.get("trade_date") is None:
            dates.append(r.get("trade_date"))
        if len(dates) > SOLD_MEMORY_DAYS:
            break
        for c, start in (r.get("holdings_since") or {}).items():
            if c not in held:
                starts.setdefault(c, start)
    out = {}
    for c, start in starts.items():
        if not start or c not in history.close.columns:
            continue
        col = history.close[c].dropna()
        if col.empty or start < str(col.index[0]):
            continue
        after = col[[str(d) >= start for d in col.index]]
        if len(after):
            out[c] = float(after.iloc[0])
    return out


def _sold_every_day(code: str, flows: list[dict]) -> bool:
    days = flows[-SELL_DAYS:]
    return len(days) == SELL_DAYS and all(
        (f := day.get(code)) is not None and f.trust_net_shares + f.foreign_net_shares < 0 for day in days)


@dataclass(frozen=True)
class Bench:
    """What the thesis tests hold a name's 20-day return against: the AI peers' median for the names in `ai`, the
    TAIEX for the others. From 11/5 the whole AI group fell 24-33% over 20 days against the TAIEX's 13-20%, and 20 of
    the 31 names the anchor sold as broken had only fallen with their peers (2026-11-11 design §1)."""
    taiex: float | None
    peers: float | None = None
    ai: frozenset[str] = frozenset()

    def of(self, code: str) -> tuple[float | None, str]:
        if code in self.ai and self.peers is not None:
            return self.peers, "AI 同業中位數"
        return self.taiex, "加權"


def thesis_bench(feats: dict, universe: dict, taiex_ret20: float | None, tsmc: str) -> Bench:
    """The AI names other than TSMC, with the median of their 20-day returns from the same features the ranking uses."""
    ai = frozenset(c for c, info in universe.items() if info.is_ai and c != tsmc)
    r20 = [f.ret20 for c in ai if (f := feats.get(c)) is not None and f.ret20 is not None]
    return Bench(taiex_ret20, float(median(r20)) if r20 else None, ai)


def _thesis_broken(code: str, f, flows: list[dict], entry: dict[str, float], bench: Bench) -> str | None:
    sue = f.raw.get("sue")
    if sue is not None and sue < SUE_BROKEN:
        return f"標準化未預期營收 {sue:+.2f}"
    ref, label = bench.of(code)
    lags = f.ret20 is not None and ref is not None and f.ret20 < ref
    if f.above_ma60 is False and _sold_every_day(code, flows):
        if f.ret20 is None or ref is None:         # nothing to compare: the line and the selling decide, as before
            return f"跌破 60 日線，投信加外資連 {SELL_DAYS} 日淨賣超"
        if lags:
            return f"跌破 60 日線，投信加外資連 {SELL_DAYS} 日淨賣超，20 日報酬 {f.ret20:+.1%} 落後{label} {ref:+.1%}"
    if code in entry and f.prev_close and lags:
        drop = f.prev_close / entry[code] - 1
        if drop <= DRAWDOWN_BROKEN:
            return f"較建倉價 {drop:+.1%}，20 日報酬 {f.ret20:+.1%} 落後{label} {ref:+.1%}"
    return None


def thesis_broken(held: set[str], feats: dict, flows: list[dict], entry: dict[str, float], bench: Bench) -> set[str]:
    """Holdings whose thesis broke (design §6.4); the minimum holding period does not protect them."""
    return {c for c in held if (f := feats.get(c)) is not None and _thesis_broken(c, f, flows, entry, bench)}


def _notice_detail(n) -> str:
    return f"交易所公布注意股（{n.start:%m/%d}）" if n.kind == "attention" else f"處置期間 {n.start:%m/%d}–{n.end:%m/%d}"


def holding_flags(held_w: dict[str, float], feats: dict, ranks: dict[str, int], hdays: dict[str, int],
                  tradable: set[str], flows: list[dict], entry: dict[str, float], bench: Bench,
                  tops: list[EtfTop], strategy: dict, notices: dict | None = None) -> list[HoldingFlag]:
    """`notices`: code → the exchanges' attention and disposition notices (agent.ingest.notices.active_notices)."""
    near, hard = strategy["near_cap_flag"], load_rules()["weight_cap"]
    st = strategy["structure"]
    out: list[HoldingFlag] = []
    for c, w in held_w.items():
        f = feats.get(c)
        broken = _thesis_broken(c, f, flows, entry, bench) if f is not None else None
        if broken:
            out.append(HoldingFlag(c, "thesis_broken", broken))
        if near.get(c, near["default"]) < w <= hard.get(c, hard["default"]):
            out.append(HoldingFlag(c, "near_cap", f"權重 {w:.2%}，接近上限"))
        if hdays.get(c, 10 ** 6) < strategy["min_hold_days"] and (broken or ranks.get(c, 10 ** 6) > st["sell_rank_min"]):
            out.append(HoldingFlag(c, "min_hold_sell_signal",
                                   f"持有 {hdays[c]} 天（未滿 {strategy['min_hold_days']} 天），排名 {ranks.get(c, '無')}"))
        if c not in tradable:
            out.append(HoldingFlag(c, "no_price", "沒有可用的前日收盤價，今天不能交易"))
        out += [HoldingFlag(c, n.kind, _notice_detail(n)) for n in (notices or {}).get(c, ())]
    a = strategy["active_share"]
    drivers: dict[str, str] = {}
    for etf_code, share, diff in check_active_share(held_w, tops, a["min"], a["min_diff_names"]):
        etf = next(e for e in tops if e.etf == etf_code)
        overlap = {c: min(w, etf.weights[c]) for c, w in held_w.items() if c in etf.weights and c != strategy["tsmc_code"]}
        if overlap:
            c = max(overlap, key=lambda k: (overlap[k], k))
            drivers.setdefault(c, f"{etf_code} 的 Active Share {share:.1%}（{diff} 檔不同），重疊最大")
    out += [HoldingFlag(c, "active_share_driver", d) for c, d in drivers.items()]
    return sorted(out, key=lambda x: (x.ticker, KIND_ORDER.index(x.kind)))


def constraint_rows(tickers: list[str], weights_now: dict[str, float], feats: dict, universe: dict, strategy: dict,
                    rules: dict) -> list[ConstraintRow]:
    caps, add = rules["weight_cap"], strategy["add_cap"]
    rows = []
    for c in sorted(tickers):
        f, info = feats.get(c), universe[c]
        vol_cap = strategy["high_vol"]["cap"] if f is not None and (f.vol20 or 0) > strategy["high_vol"]["vol20"] else None
        cap = min(add.get(c, add["default"]), vol_cap if vol_cap is not None else 1.0)
        w = weights_now.get(c, 0.0)
        rows.append(ConstraintRow(c, caps.get(c, caps["default"]), add.get(c, add["default"]), vol_cap, w,
                                  max(cap - w, 0.0), f.lot_pct_nav if f else None,
                                  f.adv20 / 1e8 if f is not None and f.adv20 else None, info.theme_group,
                                  bool(f is not None and (f.beta_1y_raw or 0) >= strategy["high_beta_threshold"])))
    return rows


def bucket_usage(weights: dict[str, float], feats: dict, universe: dict, strategy: dict,
                 regime: str) -> dict[str, tuple[float, float]]:
    gcap = strategy["theme_group_cap"]["risk_off" if regime == "risk_off" else "default"]
    used: dict[str, float] = {}
    for c, w in weights.items():
        if c != strategy["tsmc_code"] and c in universe:
            used[universe[c].theme_group] = used.get(universe[c].theme_group, 0.0) + w
    out = {g: (u, gcap) for g, u in sorted(used.items())}
    hb = sum(w for c, w in weights.items() if c in feats and (feats[c].beta_1y_raw or 0) >= strategy["high_beta_threshold"])
    out["high_beta"] = (hb, strategy["regimes"][regime]["high_beta_cap"])
    return out


def active_share_rows(weights: dict[str, float], tops: list[EtfTop], strategy: dict) -> list[tuple[str, int, float]]:
    top = our_top15(weights)
    rows = [(e.etf, sum(1 for c in top if c in e.weights), active_share(top, e.weights)) for e in tops]
    return sorted(rows, key=lambda r: (r[2], r[0]))
