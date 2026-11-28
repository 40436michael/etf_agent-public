"""Independent risk gate (design §5.4): recompute everything from target share counts, trust nothing else.

Plan 2 adds the LLM-only checks (tilt budget, flag responses, numbers in narratives).
"""
from dataclasses import dataclass
from datetime import date

from agent.features.baselines import DEFENSIVE_GROUPS, last_days, turnover_cap
from agent.features.factors import StockFeatures
from agent.ingest.datapack import DataPack
from agent.risk.active_share import EtfTop, check_active_share
from agent.risk.simulate import derive_orders, simulate
from agent.universe import StockInfo

ORDER = {"risk_off": 0, "neutral": 1, "risk_on": 2}
TOL = 1e-6
DEFENSIVE_TOL = 0.005        # lot rounding below the defensive floor
TURNOVER_TOL = 0.002


@dataclass(frozen=True)
class GateError:
    code: str
    path: str
    value: object
    expected: str
    hint: str


@dataclass(frozen=True)
class GateContext:
    dp: DataPack
    prev_close: dict[str, float]
    features: dict[str, StockFeatures]
    universe: dict[str, StockInfo]
    strategy: dict
    rules: dict
    regime: str
    suggested_regime: str
    holding_days: dict[str, int]
    thesis_broken: set[str]
    etfs: list[EtfTop]
    trade_date: date
    is_day1: bool
    regime_changed: bool
    day1_cash_band: tuple[float, float] | None
    compliance: frozenset[str]
    halted: frozenset[str] = frozenset()
    rebuild: bool = False                     # the lag mode's rebuild day: its cap, and no 5-day minimum hold


def run_gate(ctx: GateContext, target_shares: dict[str, int]) -> list[GateError]:
    S, R, F, U = ctx.strategy, ctx.rules, ctx.features, ctx.universe
    errs: list[GateError] = []

    def err(code, path, value, expected, hint):
        errs.append(GateError(code, path, value, expected, hint))

    current = ctx.dp.tradable_shares
    for c in sorted(ctx.halted):
        if target_shares.get(c, 0) != current.get(c, 0):
            err("E_HALTED", f"target/{c}", target_shares.get(c, 0), f"維持 {current.get(c, 0)} 股",
                "停止交易的股票當天不能買賣")
    for c, n in sorted(target_shares.items()):
        if c not in U:     # an off-list holding with no close cannot be sold today; anything else is an error
            if n > 0 and not (ctx.prev_close.get(c) is None and n == current.get(c, 0)):
                err("E_UNIVERSE", f"target/{c}", c, "公告的 150 檔", "刪除這檔，改從短名單挑")
        elif n < 0:
            err("E_OVERSELL", f"target/{c}", n, "≥ 0", "賣出不能超過可交易持股")
        elif n % R["lot_size"]:
            err("E_OVERSELL", f"target/{c}", n, "1000 的倍數", "股數取整張")
        elif ctx.prev_close.get(c) is None and n != current.get(c, 0):
            err("E_UNIVERSE", f"target/{c}", n, f"維持 {current.get(c, 0)} 股", "沒有前日收盤價的股票不能交易")
    if errs:
        return errs

    nav, cash = ctx.dp.account.nav_tradable, ctx.dp.account.cash
    prices = {c: 0.0 for c in current} | ctx.dp.prices_from_pack | ctx.prev_close
    target = {c: n for c, n in target_shares.items() if n > 0}
    orders = derive_orders(target, current)
    sim = simulate(cash, current, prices, orders, R["fee_rate"], R["sell_tax_rate"])
    w = sim.weights_after
    w0 = {c: n * prices[c] / nav for c, n in current.items()}
    increased = {c for c in target if target[c] > current.get(c, 0)}
    reg = S["regimes"][ctx.regime]

    if sim.cash_after < 0:
        err("E_FUNDS", "cash", round(sim.cash_after), "≥ 0", "減少買進或增加賣出")
    lo, hi = S["holdings_target"]["min"], S["holdings_target"]["max"]
    if not lo <= sim.holdings_count_after <= hi:
        err("E_COUNT", "holdings", sim.holdings_count_after, f"{lo}–{hi} 檔", "增減尾端部位")

    add, caps, trim_to = S["add_cap"], R["weight_cap"], S["passive_trim_to"]
    for c in sorted(increased):
        cap = add.get(c, add["default"])
        if w.get(c, 0) > cap + TOL:
            err("E_CAP", f"weights/{c}", round(w[c], 4), f"加碼後 ≤ {cap:.1%}", f"把 {c} 降到 {cap:.1%} 以下")
        if (F[c].vol20 or 0) > S["high_vol"]["vol20"] and w.get(c, 0) > S["high_vol"]["cap"] + TOL:
            err("E_CAP", f"weights/{c}", round(w[c], 4), f"20 日波動 >60% 的個股 ≤ {S['high_vol']['cap']:.0%}",
                f"把 {c} 降到 {S['high_vol']['cap']:.0%} 以下")
    for c, x in sorted(w0.items()):
        if c in ctx.halted or c not in ctx.prev_close:
            continue                     # cannot trade today (E_HALTED keeps its shares); trimmed once it can
        if x > caps.get(c, caps["default"]) + TOL and w.get(c, 0) > trim_to.get(c, trim_to["default"]) + TOL:
            err("E_PASSIVE_CAP", f"weights/{c}", round(w.get(c, 0), 4),
                f"≤ {trim_to.get(c, trim_to['default']):.1%}", f"{c} 已經超限，今天就要減碼")

    start = simulate(cash, current, prices, [], R["fee_rate"], R["sell_tax_rate"]).weights_after

    def top10(x: dict[str, float]) -> float:
        return sum(sorted(x.values())[-10:])

    def ai_share(x: dict[str, float]) -> float:
        return sum(v for c, v in x.items() if c in U and U[c].is_ai)

    def defensive_share(x: dict[str, float]) -> float:
        return sum(v for c, v in x.items() if c in U and not U[c].is_ai and (
            U[c].theme_group in DEFENSIVE_GROUPS or
            (F[c].beta_1y_raw is not None and F[c].beta_1y_raw <= S["defensive_beta_max"])))

    def short(metric, floor: float, tol: float = TOL) -> bool:
        """Our own buffers: a regular day that already starts below one fails only if the plan moves further away."""
        after, before = metric(w), metric(start)
        return after < floor - tol and (ctx.is_day1 or before >= floor - tol or after < before - TOL)

    if short(top10, S["top10_min"]):
        err("E_TOP10", "weights", round(top10(w), 4), f"前 10 大 ≥ {S['top10_min']:.0%}", "提高核心部位的權重")
    gcap = S["theme_group_cap"]["risk_off" if ctx.regime == "risk_off" else "default"]
    groups: dict[str, float] = {}
    for c, x in w.items():
        if c != S["tsmc_code"] and c in U:
            groups[U[c].theme_group] = groups.get(U[c].theme_group, 0.0) + x
    for g, x in sorted(groups.items()):
        if x > gcap + TOL and any(c in U and U[c].theme_group == g for c in increased):
            err("E_THEME_GROUP", f"groups/{g}", round(x, 4), f"≤ {gcap:.0%}", f"降低 {g} 的加碼")
    hb = [c for c in w if c in F and (F[c].beta_1y_raw or 0) >= S["high_beta_threshold"]]
    hb_w = sum(w[c] for c in hb)
    if hb_w > reg["high_beta_cap"] + TOL and any(c in increased for c in hb):
        err("E_HIGH_BETA", "high_beta", round(hb_w, 4), f"≤ {reg['high_beta_cap']:.0%}", "降低高 beta 股票的加碼")
    if short(defensive_share, reg["defensive_min"], DEFENSIVE_TOL):
        err("E_DEFENSIVE", "defensive", round(defensive_share(w), 4), f"≥ {reg['defensive_min']:.0%}",
            "加入低 beta 防守股")
    liq = S["liquidity"]
    for c in sorted(increased):
        a = F[c].adv20 or 0.0
        if a < liq["any_min_ntd"]:
            err("E_LIQUIDITY", f"target/{c}", round(a), f"20 日均成交 ≥ {liq['any_min_ntd'] / 1e8:.0f} 億元", f"不要加碼 {c}")
        elif w.get(c, 0) >= liq["core_weight"] and a < liq["core_min_ntd"]:
            err("E_LIQUIDITY", f"target/{c}", round(a), f"權重 ≥3% 需要 20 日均成交 ≥ {liq['core_min_ntd'] / 1e8:.0f} 億元",
                f"把 {c} 降到 3% 以下")
    if short(ai_share, reg["ai_min"]):
        err("E_THEME", "ai_share", round(ai_share(w), 4), f"≥ {reg['ai_min']:.0%}", "提高 AI 核心與相關股票的比重")

    cb = S["cash_buffer"]
    gross = sim.gross_trade_ratio
    if ctx.is_day1 and ctx.day1_cash_band:
        c_lo, c_hi = ctx.day1_cash_band
    else:
        c_lo = max(cb["floor_min"], cb["floor_trade_mult"] * gross)
        c_hi = min(cb["ceil_max"], R["cash_ratio"]["max"] - cb["ceil_trade_mult"] * gross)
    if not c_lo - TOL <= sim.cash_ratio_after <= c_hi + TOL:
        err("E_CASH_BAND", "cash_ratio", round(sim.cash_ratio_after, 4), f"{c_lo:.1%}–{c_hi:.1%}", "等比例調整股票部位")
    if abs(ORDER[ctx.regime] - ORDER[ctx.suggested_regime]) > 1:
        err("E_REGIME_JUMP", "regime", ctx.regime, f"{ctx.suggested_regime} 或相鄰一級", "盤勢只能偏離程式建議一級")

    if not ctx.is_day1:
        last = last_days(ctx.trade_date, R, S)
        cap = turnover_cap(S, ctx.regime, ctx.trade_date, ctx.regime_changed, ctx.rebuild, last)
        turnover = sum(o.shares * prices[o.ticker] for o in orders if o.ticker not in ctx.compliance) / nav
        if turnover > cap + TURNOVER_TOL:
            err("E_TURNOVER", "turnover", round(turnover, 4), f"≤ {cap:.0%}",
                f"最後 {S['last_days_no_rebalance']} 個交易日只做合規性交易" if last else "縮小非必要的交易")
        for c in sorted(current):
            young = ctx.holding_days.get(c, 10 ** 6) < S["min_hold_days"] and not ctx.rebuild
            if young and target.get(c, 0) < current[c] and c not in ctx.thesis_broken and c not in ctx.compliance:
                err("E_MIN_HOLD", f"target/{c}", target.get(c, 0), f"≥ {current[c]}（持有未滿 {S['min_hold_days']} 天）",
                    f"{c} 持有天數不足，不能減碼")
    if ctx.etfs:
        for etf, a, diff in check_active_share(w, ctx.etfs, S["active_share"]["min"], S["active_share"]["min_diff_names"]):
            err("E_AS", f"active_share/{etf}", round(a, 4),
                f"≥ {S['active_share']['min']:.0%} 且至少 {S['active_share']['min_diff_names']} 檔不同（目前 {diff} 檔）",
                f"把和 {etf} 重疊的持股換成非共識股")
    return errs
