"""Day 1 (10/27): cash from the gap formula and a conservative structure (design §6.6).

After four closed days the first fill is at that day's VWAP, so the invested fraction f (measured at the
10/22 close) must keep cash ≥ 0 if prices gap up and ≤ 25% if they gap down:
    f ≤ 1 ÷ [(1 + ĝ + band)(1 + fee)]      f ≥ 0.75 ÷ (1 + ĝ − band)
Without a reliable gap estimate the band is the ±10% price limit. f is the upper bound minus 3 points,
the one rule that reproduces both examples in §6.6.
"""
import copy
from dataclasses import replace
from datetime import date

from agent.features.baselines import BaselineContext
from agent.features.factors import StockFeatures
from agent.ingest.intl import IntlQuote
from agent.ingest.taifex import FuturesNight
from agent.universe import StockInfo


def day1_invest_bounds(g_hat: float, band: float, fee_rate: float = 0.001425) -> tuple[float, float]:
    return 0.75 / (1 + g_hat - band), 1 / ((1 + g_hat + band) * (1 + fee_rate))


def day1_invest_fraction(g_hat: float | None, cfg: dict) -> tuple[float, float, float]:
    if g_hat is None:
        lo, hi = day1_invest_bounds(0.0, cfg["gap_band_without_estimate"])
    else:
        lo, hi = day1_invest_bounds(g_hat, cfg["gap_band_with_estimate"])
    return max(lo, hi - cfg["f_margin_below_upper"]), lo, hi


def estimate_gap(ftse_tw: IntlQuote | None, ref_day: date, txf: FuturesNight | None = None) -> float | None:
    """ĝ ≈ the offshore FTSE Taiwan future's move since the last Taiwan close; otherwise TAIFEX's night
    session for the trade date (its change is measured against the previous trading day's settlement)."""
    if ftse_tw is not None and ftse_tw.day > ref_day:
        return ftse_tw.chg_pct
    if txf is not None and txf.day > ref_day:
        return txf.gap_pct
    return None


def hot_names(features: dict[str, StockFeatures], universe: dict[str, StockInfo], strategy: dict) -> set[str]:
    """AI names whose 5-day return is in the top share (default 10%) — not chased on day 1."""
    r5 = {c: f.ret5 for c, f in features.items() if universe.get(c) and universe[c].is_ai and f.ret5 is not None}
    n = int(len(r5) * strategy["day1"]["exclude_5d_top_pct"])
    return set(sorted(r5, key=lambda c: (-r5[c], c))[:n]) if n else set()


def day1_context(ctx: BaselineContext) -> BaselineContext:
    """Same baseline rules, with hot names excluded and every regime's high-beta cap at most 20%."""
    strategy = copy.deepcopy(ctx.strategy)
    cap = strategy["day1"]["overlay_high_beta_cap"]
    for reg in strategy["regimes"].values():
        reg["high_beta_cap"] = min(reg["high_beta_cap"], cap)
    hot = hot_names(ctx.features, ctx.universe, ctx.strategy)
    return replace(ctx, strategy=strategy, exclude=frozenset(ctx.exclude | hot))


def rescale_to_invest(weights: dict[str, float], f: float) -> dict[str, float]:
    total = sum(weights.values())
    return {c: w * f / total for c, w in weights.items()} if total else dict(weights)
