from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from agent.config import load_strategy
from agent.features.factors import build_features, group_returns, momentum_mid, revenue_factors, zscores
from agent.features.history import History
from agent.features.risk_stats import beta, blended_beta, vol20
from agent.universe import StockInfo

STRATEGY = load_strategy()


def panel_from(rev: list[float], end: tuple[int, int], code: str = "9999") -> pd.DataFrame:
    y, m = end
    keys = []
    for _ in rev:
        keys.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    keys = keys[::-1]
    return pd.DataFrame({code: rev}, index=pd.MultiIndex.from_tuples(keys, names=["year", "month"]))


def test_beta_and_shrink():
    m = pd.Series(np.random.default_rng(1).normal(0, 0.01, 250))
    assert beta(2 * m, m, 250, 120) == pytest.approx(2.0)
    assert blended_beta(1.5, 1.3) == pytest.approx(1.268)
    assert blended_beta(None, 1.3) == pytest.approx(1.201) and blended_beta(None, None) is None


def test_vol20():
    r = pd.Series([0.01, -0.01] * 10)
    assert vol20(r) == pytest.approx(0.16287, rel=1e-4)


def test_revenue_factors_synthetic():
    rev = [100] * 12 + [110] * 9 + [130] * 4          # 25 個月，最後一個月是 2026-09
    f = revenue_factors(panel_from(rev, end=(2026, 9)), "9999", date(2026, 10, 26), 11)
    assert f["yoy3m"] == pytest.approx(0.258065, rel=1e-5)
    assert f["accel"] == pytest.approx(0.091398, rel=1e-5)
    assert f["high12"] == 1.0
    assert f["sue"] == pytest.approx(0.351763, rel=1e-5)


def test_revenue_factors_point_in_time():
    rev = [100] * 12 + [110] * 9 + [130] * 4          # 2024-10 … 2026-10
    f = revenue_factors(panel_from(rev, end=(2026, 10)), "9999", date(2026, 10, 26), 11)
    # 10/26 時 10 月營收還沒公布，面板裡有也不能用：7–9 月 390 對去年同期 300
    assert f["yoy3m"] == pytest.approx(390 / 300 - 1)


def test_revenue_factors_use_last_month_once_the_stock_has_filed():
    rev = [100] * 12 + [110] * 9 + [130] * 4          # 2024-10 … 2026-10
    filed = panel_from(rev, end=(2026, 10))
    # 11/1–11/10：已公布 10 月營收的股票用 8–10 月 390 對去年同期 310
    assert revenue_factors(filed, "9999", date(2026, 11, 3), 11)["yoy3m"] == pytest.approx(390 / 310 - 1)
    # 還沒公布的（10 月空白）照舊用 7–9 月 390 對 300
    pending = filed.copy()
    pending.loc[(2026, 10), "9999"] = float("nan")
    assert revenue_factors(pending, "9999", date(2026, 11, 3), 11)["yoy3m"] == pytest.approx(390 / 300 - 1)
    # 11 日起照舊：10 月是最新可用月，沒有就是缺值
    assert revenue_factors(pending, "9999", date(2026, 11, 11), 11)["yoy3m"] is None


def test_momentum_mid():
    p = [100.0]
    for k in range(1, 71):
        p.append(p[-1] * (1.02 if k % 2 else 1.0))
    assert momentum_mid(pd.Series(p)) == pytest.approx(80.4572, rel=1e-5)


def test_zscores_missing_is_zero():
    z = zscores({"A": 1.0, "B": 2.0, "C": 3.0, "D": None}, ["A", "B", "C", "D"])
    assert z["A"] == pytest.approx(-1.224745) and z["B"] == 0 and z["D"] == 0


def _synthetic(n_days: int = 300):
    rng = np.random.default_rng(7)
    days = [date(2025, 8, 1) + timedelta(days=i) for i in range(n_days)]
    mkt = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, n_days)) * 20000, index=days)
    codes = ["1111", "2222", "3333"]
    closes = {c: np.cumprod(1 + rng.normal(0.001 * i, 0.02, n_days)) * 100 for i, c in enumerate(codes)}
    frame = pd.DataFrame(closes, index=days)
    h = History(frame.copy(), frame.copy(), frame * 1e6)
    uni = {c: StockInfo(c, c, "twse", i + 1, "半導體", "x", "核心", "晶圓與封測") for i, c in enumerate(codes)}
    return uni, h, mkt, days[-1]


def test_missing_revenue_source_gives_zero_z():     # Review Focus 4：整個營收 panel 是空的
    uni, h, mkt, asof = _synthetic()
    feats = build_features(uni, h, mkt, pd.DataFrame(), [], {}, [], [], 1e9, asof, STRATEGY, set())
    assert all(f.z["accel"] == 0 and f.z["sue"] == 0 for f in feats.values())
    assert all("revenue" in f.missing for f in feats.values())
    assert all(f.beta is not None and f.vol20 is not None for f in feats.values())
    assert set(feats["1111"].scores) == {"risk_on", "neutral", "risk_off"}


def test_a_hot_week_no_longer_marks_down_a_new_buy():
    """docs/research/kaggle-hf-references-2026-10-27.md: AI names in the week's top 10% beat the AI average by 1.0%
    over the next 10 days and 1.8% over 20 (2024-02 to 2026-10), so a hot week costs a new buy nothing."""
    rng = np.random.default_rng(11)
    days = [date(2025, 8, 1) + timedelta(days=i) for i in range(300)]
    mkt = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, 300)) * 20000, index=days)
    codes = [str(1000 + i) for i in range(10)]            # ten AI names, so the top 10% is one of them
    frame = pd.DataFrame({c: np.cumprod(1 + rng.normal(0, 0.02, 300)) * 100 for c in codes}, index=days)
    frame.iloc[-5:, 0] *= 1.3
    h = History(frame.copy(), frame.copy(), frame * 1e6)
    uni = {c: StockInfo(c, c, "twse", i + 1, "半導體", "x", "核心", "晶圓與封測") for i, c in enumerate(codes)}
    args = (uni, h, mkt, pd.DataFrame(), [], {}, [], [], 1e9, days[-1], STRATEGY)
    held, new = build_features(*args, set()), build_features(*args, {"1000"})
    assert new["1000"].ret5 == max(f.ret5 for f in new.values())
    assert new["1000"].scores == held["1000"].scores


def test_a_twenty_day_blend_moves_momentum_toward_the_last_month():
    """docs/research/kaggle-hf-references-2026-10-27.md: in the 150 names the 20-day return predicts the next 20 days
    (rank IC +0.054, t 2.6) where the 60-day skip-5 momentum does not; momentum.blend_20d mixes it in, 0 keeps today's."""
    rng = np.random.default_rng(7)
    days = [date(2025, 8, 1) + timedelta(days=i) for i in range(300)]
    mkt = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, 300)) * 20000, index=days)
    codes = [str(1000 + i) for i in range(10)]
    frame = pd.DataFrame({c: np.cumprod(1 + rng.normal(0.001, 0.02, 300)) * 100 for c in codes}, index=days)
    frame.iloc[-20:, 0] *= np.linspace(1.0, 1.25, 20)          # 1000 had a strong last month
    h = History(frame.copy(), frame.copy(), frame * 1e6)
    uni = {c: StockInfo(c, c, "twse", i + 1, "半導體", "x", "核心", "晶圓與封測") for i, c in enumerate(codes)}

    def run(blend):                                            # the group part off, so the 20-day blend shows alone
        s = dict(STRATEGY, momentum=dict(STRATEGY["momentum"], blend_20d=blend, group_blend=0.0))
        return build_features(uni, h, mkt, pd.DataFrame(), [], {}, [], [], 1e9, days[-1], s, set())
    assert STRATEGY["momentum"]["blend_20d"] == 0.5          # on from 10/28, chosen after a side-by-side on 10/27
    off, half, full = run(0), run(0.5), run(1.0)
    z20 = zscores({c: full[c].ret20 for c in codes}, codes, STRATEGY["winsorize_z"])
    assert all(full[c].z["momentum_mid"] == pytest.approx(z20[c] if full[c].above_ma60 is not False else 0.0)
               for c in codes)
    assert off["1000"].z["momentum_mid"] < half["1000"].z["momentum_mid"] < full["1000"].z["momentum_mid"]
    assert half["1000"].scores["risk_on"] > off["1000"].scores["risk_on"]


def test_group_returns_leave_the_stock_out_and_need_enough_members():
    r = {"A": 0.10, "B": 0.20, "C": 0.30, "D": None, "E": 0.05}
    g = {"A": "x", "B": "x", "C": "x", "D": "x", "E": "y"}
    out = group_returns(r, g, min_others=2)
    assert out["A"] == pytest.approx(0.25) and out["C"] == pytest.approx(0.15)
    assert out["D"] == pytest.approx(0.20)                    # no return of its own, its group's still counts
    assert out["E"] is None                                   # alone in its group


def test_a_theme_groups_last_month_lifts_its_members_even_below_their_average():
    """docs/research/paper-review-2026-10-28.md: within the AI theme groups the group's 20-day return, the stock left
    out, predicts the next 20 days better than the stock's own momentum (rank IC +0.071 against +0.054), best with the
    60-day-average filter kept to the stock's own part; momentum.group_blend mixes it in, 0 keeps today's."""
    rng = np.random.default_rng(5)
    days = [date(2025, 8, 1) + timedelta(days=i) for i in range(300)]
    mkt = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, 300)) * 20000, index=days)
    hot, cold = [str(1000 + i) for i in range(5)], [str(2000 + i) for i in range(5)]
    frame = pd.DataFrame({c: np.cumprod(1 + rng.normal(0.0005, 0.01, 300)) * 100 for c in hot + cold}, index=days)
    frame.iloc[-20:, 1:5] *= np.linspace(1.0, 1.3, 20)[:, None]    # the rest of 1000's group rose 30% in a month
    frame.iloc[-20:, 0] *= np.linspace(1.0, 0.85, 20)              # while 1000 fell below its 60-day average
    h = History(frame.copy(), frame.copy(), frame * 1e6)
    uni = {c: StockInfo(c, c, "twse", i + 1, "電子", "x", "核心", "記憶體" if c in hot else "散熱與電源")
           for i, c in enumerate(hot + cold)}

    def run(g):
        s = dict(STRATEGY, momentum=dict(STRATEGY["momentum"], group_blend=g))
        return build_features(uni, h, mkt, pd.DataFrame(), [], {}, [], [], 1e9, days[-1], s, set())
    assert STRATEGY["momentum"]["group_blend"] == 0.5          # on from the 10/29 evening, chosen after a side-by-side on 10/28
    off, on = run(0.0), run(0.5)
    assert off["1000"].above_ma60 is False and off["1000"].z["momentum_mid"] == 0.0
    assert on["1000"].z["momentum_mid"] > 0                     # its group's month counts, though its own trend broke
    assert on["1000"].scores["risk_on"] > off["1000"].scores["risk_on"]
    assert all(on[c].z["momentum_mid"] < off[c].z["momentum_mid"] for c in cold if off[c].z["momentum_mid"] > 0)
