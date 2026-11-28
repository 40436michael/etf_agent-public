import copy
from dataclasses import replace
from datetime import date

from agent.features.baselines import build_baseline, build_baselines
from tests.baseline_helpers import STRATEGY, group_sums, held_pack, make_ctx, make_env
from tests.dplan_helpers import custom_pack

UNI, FEATS, PRICES = make_env()
TOL = 0.002          # one lot of a 400-NTD stock is 0.04% of NAV; rounding stays well inside this


def holding_weights() -> dict[str, float]:
    w = {"2330": 0.21} | {f"{3001 + i}": 0.05 for i in range(11)}      # 3001–3011 core
    w |= {"2801": 0.025, "2802": 0.025, "3026": 0.01, "3036": 0.01, "3037": 0.01}
    w |= {f"{3014 + i}": 0.01 for i in range(5)}                        # 3014–3018 tail
    return w


def test_day1_neutral_structure():
    b = build_baseline(make_ctx(), "neutral")
    n = len(b.target_shares)
    assert 21 <= n <= 24 and 0.20 - TOL <= b.weights["2330"] <= 0.22 + TOL
    core = [c for c, r in b.roles.items() if r == "core"]
    assert core and all(0.03 - TOL <= b.weights[c] <= 0.09 + 1e-9 for c in core)
    assert b.high_beta_weight <= 0.35 + 1e-9 and b.defensive_weight >= 0.05 - TOL and b.ai_weight >= 0.70
    assert max(group_sums(b, UNI).values()) <= 0.20 + 1e-9
    assert all(FEATS[c].adv20 >= 1e8 for c in b.target_shares) and "2901" not in b.target_shares
    assert "3002" not in core                                          # 20 日均成交 2 億，不能當核心
    assert b.weights.get("3005", 0) <= 0.04 + TOL                      # 20 日波動 65%，上限 4%
    assert 0.02 - TOL <= b.est_cash_ratio <= 0.05 + TOL


def test_risk_off_structure():
    b = build_baseline(make_ctx(), "risk_off")
    assert b.defensive_weight >= 0.15 - TOL and 0.22 - TOL <= b.weights["2330"] <= 0.24 + TOL
    assert b.high_beta_weight <= 0.20 + 1e-9 and max(group_sums(b, UNI).values()) <= 0.15 + 1e-9
    assert 21 <= len(b.target_shares) <= 24


def test_trading_rules():
    w0 = holding_weights()
    days = {c: 10 for c in w0} | {"3036": 2}
    b = build_baseline(make_ctx(held_pack(w0, 0.11), day1=False, holding_days=days), "neutral")
    assert b.target_shares.get("3026", 0) > 0          # 排名 26，留著
    assert b.target_shares.get("3036", 0) > 0          # 排名 36，但只持有 2 天
    assert b.target_shares.get("3037", 0) == 0         # 排名 37、持有 10 天，賣出
    assert b.target_shares.get("3013", 0) == 0         # 排名 13 的新股不買
    turnover = sum(abs(b.weights.get(c, 0) - w0.get(c, 0)) for c in set(b.weights) | set(w0) if c not in b.compliance)
    assert turnover <= 0.12 + TOL


def test_a_holding_whose_thesis_broke_is_sold_even_inside_the_ideal_portfolio():
    w0 = holding_weights()
    ctx = make_ctx(held_pack(w0, 0.11), day1=False, regime_changed=True, holding_days={c: 10 for c in w0},
                   thesis_broken={"3014", "2801"})      # 盤勢改變日的換手上限 25%，放得下整筆賣出
    b = build_baseline(ctx, "neutral")
    assert b.target_shares.get("3014", 0) == 0         # 排名 14 的尾端，論點失效
    assert b.target_shares.get("2801", 0) == 0         # 防守池，論點失效
    assert b.defensive_weight >= STRATEGY["regimes"]["neutral"]["defensive_min"] - TOL


def test_passive_overweight_trimmed():     # Review Focus 5
    w0 = holding_weights() | {"3001": 0.106}
    b = build_baseline(make_ctx(held_pack(w0, 0.054), day1=False, holding_days={c: 10 for c in w0}), "neutral")
    assert b.weights["3001"] <= 0.09 + TOL and "3001" in b.compliance


def test_fail_closed_no_new_names():
    w0 = holding_weights()
    b = build_baseline(make_ctx(held_pack(w0, 0.11), day1=False, fail_closed=True,
                                holding_days={c: 10 for c in w0}), "neutral")
    assert set(b.target_shares) <= set(w0)


def test_last_three_days_only_compliance():
    w0 = holding_weights()
    dp = held_pack(w0, 0.11)
    b = build_baseline(make_ctx(dp, day1=False, trade_date=date(2026, 11, 25), holding_days={c: 10 for c in w0}),
                       "neutral")
    assert b.target_shares == dp.tradable_shares


def test_lots_respect_caps_after_fees():
    """A high-priced, high-volatility top pick: whole lots and fees must not push it past 4% (or anything past 9%)."""
    from dataclasses import replace
    ctx = make_ctx()
    feats = dict(ctx.features)
    feats["3001"] = replace(feats["3001"], vol20=0.65, prev_close=3333.0, lot_pct_nav=0.003333)
    feats["3003"] = replace(feats["3003"], prev_close=4777.0, lot_pct_nav=0.004777)
    prices = dict(ctx.prev_close) | {"3001": 3333.0, "3003": 4777.0}
    ctx = replace(ctx, features=feats, prev_close=prices)
    for regime in ("risk_on", "neutral", "risk_off"):
        b = build_baseline(ctx, regime)
        assert b.weights.get("3001", 0) <= 0.04 + 1e-9
        assert max(w for c, w in b.weights.items() if c != "2330") <= 0.09 + 1e-9


def test_deterministic():
    assert build_baselines(make_ctx()) == build_baselines(make_ctx())
    assert set(build_baselines(make_ctx())) == {"risk_on", "neutral", "risk_off"}


def test_off_list_holding_sold_in_every_mode():
    _, _, prices = make_env()
    w0 = holding_weights()
    hold = {c: (int(round(w * 1e9 / prices[c] / 1000)) * 1000, prices[c]) for c, w in w0.items()}
    dp = custom_pack(0.05e9, hold | {"9999": (100_000, 300.0)})            # 規格書 §3.1 的範例就持有清單外的 2049
    ctx = make_ctx(dp, day1=False, holding_days={c: 10 for c in w0} | {"9999": 2})
    ctx = replace(ctx, prev_close=ctx.prev_close | {"9999": 300.0})
    for b in list(build_baselines(ctx).values()) + [build_baseline(replace(ctx, trade_date=date(2026, 11, 25)), "neutral")]:
        assert b.target_shares.get("9999", 0) == 0 and "9999" in b.compliance


def test_holding_without_exchange_close_is_kept():     # Review Focus 2
    w0 = holding_weights()
    ctx = make_ctx(held_pack(w0, 0.11), day1=False, holding_days={c: 10 for c in w0})
    feats = dict(ctx.features)
    feats["3037"] = replace(feats["3037"], prev_close=None)
    ctx = replace(ctx, features=feats, prev_close={c: p for c, p in ctx.prev_close.items() if c != "3037"})
    for b in build_baselines(ctx).values():
        assert b.target_shares["3037"] == ctx.dp.tradable_shares["3037"]


def test_core_refills_when_high_beta_cap_binds():      # 10/22 實資料：第一天高 beta 上限 20%，核心只剩 5 檔、現金 21%
    ctx = make_ctx()
    feats = dict(ctx.features)
    for i in range(15):                                  # 排名前 15 的 AI 股全是高 beta
        feats[f"{3001 + i}"] = replace(feats[f"{3001 + i}"], beta_1y_raw=1.7)
    strategy = copy.deepcopy(ctx.strategy)
    for reg in strategy["regimes"].values():
        reg["high_beta_cap"] = 0.20
    b = build_baseline(replace(ctx, features=feats, strategy=strategy), "neutral")
    core = [c for c, r in b.roles.items() if r == "core"]
    assert 10 <= len(core) <= 12 and 0.02 - TOL <= b.est_cash_ratio <= 0.05 + TOL
    assert b.high_beta_weight <= 0.20 + 1e-9 and max(group_sums(b, UNI).values()) <= 0.20 + 1e-9
