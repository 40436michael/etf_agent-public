from datetime import date

import pytest

from agent.features.baselines import build_baseline
from agent.risk.active_share import EtfTop, our_top15
from agent.risk.gate import GateContext, run_gate
from tests.baseline_helpers import held_pack, make_ctx

BCTX = make_ctx()
BASE = build_baseline(BCTX, "neutral")


def gctx(bctx=BCTX, regime="neutral", suggested="neutral", etfs=(), band=(0.02, 0.05), compliance=frozenset()):
    return GateContext(bctx.dp, bctx.prev_close, bctx.features, bctx.universe, bctx.strategy, bctx.rules, regime,
                       suggested, bctx.holding_days, bctx.thesis_broken, list(etfs), bctx.trade_date, bctx.is_day1,
                       bctx.regime_changed, band if bctx.is_day1 else None, compliance)


def shares_for(code: str, weight: float) -> int:
    return int(weight * 1e9 / BCTX.prev_close[code] / 1000) * 1000


def test_baseline_passes():
    assert run_gate(gctx(), BASE.target_shares) == []


def outside_universe(t):
    return gctx(), t | {"9999": 1000}


def negative_shares(t):
    return gctx(), t | {"3001": -1000}


def drop_to_19(t):
    keep = sorted(t, key=lambda c: -BASE.weights[c])[:19]
    return gctx(), {c: t[c] for c in keep}


def add_to_9_5pct(t):
    core = next(c for c, r in BASE.roles.items() if r == "core")
    return gctx(), t | {core: shares_for(core, 0.095)}


def tsmc_to_23_8pct(t):
    return gctx(), t | {"2330": shares_for("2330", 0.238)}


def illiquid_new_name(t):
    return gctx(), t | {"2901": shares_for("2901", 0.01)}


def cash_above_ceiling(t):
    cut = sorted((c for c, r in BASE.roles.items() if r == "core"), key=lambda c: -BASE.weights[c])[:2]
    return gctx(), {c: n for c, n in t.items() if c not in cut} | {"2803": shares_for("2803", 0.01),
                                                                   "2804": shares_for("2804", 0.01)}


def ai_below_min(t):
    core = sorted((c for c, r in BASE.roles.items() if r == "core"), key=lambda c: -BASE.weights[c])[:5]
    out = {c: n for c, n in t.items() if c not in core}
    return gctx(), out | {c: shares_for(c, 0.05) for c in ("2803", "2804", "2805", "2806", "2807")}


def clone_an_etf(t):
    return gctx(etfs=[EtfTop("00981A", date(2026, 10, 26), our_top15(BASE.weights))]), t


def keep_passive_overweight(_):
    w0 = {"2330": 0.21, "3001": 0.106} | {f"{3002 + i}": 0.05 for i in range(10)} | {"2801": 0.025, "2802": 0.025}
    w0 |= {f"{3014 + i}": 0.01 for i in range(9)}
    bctx = make_ctx(held_pack(w0, 0.034), day1=False, holding_days=dict.fromkeys(w0, 10))
    return gctx(bctx), dict(bctx.dp.tradable_shares)


def regime_jump(t):
    return gctx(regime="risk_on", suggested="risk_off"), t


@pytest.mark.parametrize("mutate,code", [
    (outside_universe, "E_UNIVERSE"), (negative_shares, "E_OVERSELL"), (drop_to_19, "E_COUNT"),
    (add_to_9_5pct, "E_CAP"), (tsmc_to_23_8pct, "E_CAP"), (illiquid_new_name, "E_LIQUIDITY"),
    (cash_above_ceiling, "E_CASH_BAND"), (ai_below_min, "E_THEME"), (clone_an_etf, "E_AS"),
    (keep_passive_overweight, "E_PASSIVE_CAP"), (regime_jump, "E_REGIME_JUMP"),
])
def test_each_check(mutate, code):
    ctx, target = mutate(dict(BASE.target_shares))
    errs = run_gate(ctx, target)
    assert code in {e.code for e in errs}
    assert all(e.hint for e in errs)


def test_start_outside_our_buffers_fails_only_when_worse():
    # 一般日：起始組合的 AI 占比 40%、前 10 大 64%，已經低於我們的緩衝（規格書 §3.1 的範例也是這樣）
    w0 = {"2330": 0.10} | {f"{2801 + j}": 0.06 for j in range(9)} | {f"{3001 + i}": 0.025 for i in range(12)}
    bctx = make_ctx(held_pack(w0, 0.06), day1=False, holding_days=dict.fromkeys(w0, 10))
    hold = dict(bctx.dp.tradable_shares)
    assert run_gate(gctx(bctx), hold) == []
    worse = {c: n for c, n in hold.items() if c not in ("2801", "3001", "3002")}
    assert {"E_THEME", "E_TOP10"} <= {e.code for e in run_gate(gctx(bctx), worse)}


def test_all_young_start_with_spare_cash_passes():      # 第二天：每檔只持有 1 天、現金 12%
    w0 = {"2330": 0.21} | {f"{3001 + i}": 0.05 for i in range(11)} | {"2801": 0.025, "2802": 0.025}
    w0 |= {f"{3014 + i}": 0.01 for i in range(8)}
    bctx = make_ctx(held_pack(w0, 0.12), day1=False, holding_days=dict.fromkeys(w0, 1))
    for reg in ("risk_on", "neutral", "risk_off"):
        b = build_baseline(bctx, reg)
        assert run_gate(gctx(bctx, regime=reg, suggested=reg, compliance=b.compliance), b.target_shares) == [], reg


def test_holdings_with_no_price_anywhere_are_kept():   # Review Focus 2：平台以 0 計入淨值，不能下單
    from dataclasses import replace
    from agent.features.baselines import build_baselines
    from tests.dplan_helpers import custom_pack
    w0 = {"2330": 0.21} | {f"{3001 + i}": 0.05 for i in range(11)} | {"2801": 0.025, "2802": 0.025}
    w0 |= {f"{3014 + i}": 0.01 for i in range(8)}
    base = held_pack(w0, 0.11)
    hold = {h.code: (h.shares, h.close_price) for h in base.holdings} | {"9999": (100_000, 300.0)}
    dp = custom_pack(base.account.cash, hold)
    dp = replace(dp, holdings=tuple(replace(h, close_price=None) if h.code in ("3016", "9999") else h
                                    for h in dp.holdings))
    bctx = make_ctx(dp, day1=False, holding_days=dict.fromkeys(hold, 10))
    feats = dict(bctx.features)
    feats["3016"] = replace(feats["3016"], prev_close=None)
    bctx = replace(bctx, features=feats, prev_close={c: p for c, p in bctx.prev_close.items() if c != "3016"})
    for reg, b in build_baselines(bctx).items():
        assert b.target_shares["3016"] == dp.tradable_shares["3016"] and b.target_shares["9999"] == 100_000
        errs = run_gate(gctx(bctx, regime=reg, suggested=reg, compliance=b.compliance), b.target_shares)
        assert "E_UNIVERSE" not in {e.code for e in errs}
