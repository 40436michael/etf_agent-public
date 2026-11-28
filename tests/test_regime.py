from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from agent.config import load_strategy
from agent.features.regime import compute_regime, score_signals, suggest_regime

CFG = load_strategy()["regime_score"]
N = 300
DAYS = [date(2025, 8, 1) + timedelta(days=i) for i in range(N)]
ASOF = DAYS[-1]


def panel(**cols) -> pd.DataFrame:
    """Flat, quiet defaults; override any column with an array of length N."""
    rng = np.random.default_rng(3)
    base = {"TAIEX": 20000 * np.cumprod(1 + rng.normal(0, 0.01, N)), "OTC": np.full(N, 300.0),
            "FOREIGN_NET": np.zeros(N), "UP_RATIO": np.full(N, 0.5), "SOX": np.full(N, 5000.0),
            "TWD": np.full(N, 30.0)}
    base.update(cols)
    return pd.DataFrame(base, index=DAYS)


def ramp(start: float, end: float) -> np.ndarray:
    return np.linspace(start, end, N)


def last_n(base: float, n: int, value: float) -> np.ndarray:
    a = np.full(N, base)
    a[-n:] = value
    return a


@pytest.mark.parametrize("s,prev,days,dir_,tx,sx,exp", [
    (2, None, None, None, None, None, "risk_on"),
    (-3, None, None, None, None, None, "risk_off"),
    (-1, "risk_off", 9, -1, None, None, "risk_off"),     # 遲滯
    (0, "risk_off", 9, -1, None, None, "neutral"),
    (1, "risk_off", 1, -1, None, None, "risk_off"),      # 冷卻期內不往回
    (1, "risk_off", 1, -1, 0.032, None, "neutral"),      # 加權單日 +3.2% 解除冷卻
    (-4, "neutral", 1, -1, None, None, "risk_off"),      # 同方向可以
])
def test_suggest_regime(s, prev, days, dir_, tx, sx, exp):
    assert suggest_regime(s, prev, days, dir_, tx, sx, CFG) == exp


def test_taiex_trend():
    assert score_signals(panel(TAIEX=ramp(20000, 26000)), ASOF, CFG)[0]["taiex_trend"] == 1
    assert score_signals(panel(TAIEX=ramp(26000, 20000)), ASOF, CFG)[0]["taiex_trend"] == -1
    assert score_signals(panel(TAIEX=np.full(N, 20000.0)), ASOF, CFG)[0]["taiex_trend"] == 0


def test_otc_sox_breadth():
    up = score_signals(panel(OTC=last_n(300, 1, 309), SOX=last_n(5000, 1, 5200), UP_RATIO=last_n(0.5, 5, 0.7)), ASOF, CFG)[0]
    assert (up["otc_5d"], up["sox_5d"], up["breadth_5d"]) == (1, 1, 1)
    dn = score_signals(panel(OTC=last_n(300, 1, 282), SOX=last_n(5000, 1, 4700), UP_RATIO=last_n(0.5, 5, 0.3)), ASOF, CFG)[0]
    assert (dn["otc_5d"], dn["sox_5d"], dn["breadth_5d"]) == (-1, -1, -1)


def test_volatility():
    rng = np.random.default_rng(5)
    calm_end = np.r_[rng.normal(0, 0.02, N - 30), rng.normal(0, 0.003, 30)]
    assert score_signals(panel(TAIEX=20000 * np.cumprod(1 + calm_end)), ASOF, CFG)[0]["volatility"] == 1
    wild_end = np.r_[rng.normal(0, 0.005, N - 30), rng.normal(0, 0.01, 15), rng.normal(0, 0.04, 15)]
    assert score_signals(panel(TAIEX=20000 * np.cumprod(1 + wild_end)), ASOF, CFG)[0]["volatility"] == -1


def test_foreign_fx():
    rng = np.random.default_rng(9)
    flows = rng.normal(0, 1e10, N)
    buy = flows.copy()
    buy[-5:] = 5e9
    assert score_signals(panel(FOREIGN_NET=buy, TWD=last_n(30.0, 1, 29.8)), ASOF, CFG)[0]["foreign_fx"] == 1
    sell = flows.copy()
    sell[-5:] = -5e10
    assert score_signals(panel(FOREIGN_NET=sell, TWD=last_n(30.0, 1, 30.4)), ASOF, CFG)[0]["foreign_fx"] == -1


def test_missing_data_scores_zero():
    sig, raw = score_signals(panel(SOX=np.full(N, np.nan)), ASOF, CFG)
    assert sig["sox_5d"] == 0 and raw["sox_5d"] is None


def test_a_missing_as_of_value_is_missing_not_the_day_before():
    # 11/1: the TPEx index file came back empty, 10/30 was NaN and the score used 10/29 against 10/20 instead
    otc = last_n(300.0, 5, 282.0)
    otc[-1] = np.nan
    sox = last_n(5000.0, 3, 4700.0)
    sox[-1] = np.nan
    sig, raw = score_signals(panel(OTC=otc, SOX=sox), ASOF, CFG)
    assert (sig["otc_5d"], raw["otc_5d"]) == (0, None)
    assert (sig["sox_5d"], raw["sox_5d"]) == (0, None)


def test_a_missing_value_five_days_back_is_missing_too():
    otc = last_n(300.0, 1, 282.0)
    otc[-6] = np.nan
    sig, raw = score_signals(panel(OTC=otc), ASOF, CFG)
    assert (sig["otc_5d"], raw["otc_5d"]) == (0, None)


def test_a_market_row_missing_on_the_as_of_day_scores_its_signals_missing():
    # the TWSE pages failing leaves the day's TAIEX, foreign net and breadth NaN; yesterday must not stand in
    nan_last = lambda a: np.r_[a[:-1], np.nan]
    sig, raw = score_signals(panel(TAIEX=nan_last(ramp(26000, 20000)), FOREIGN_NET=nan_last(np.full(N, -5e10)),
                                   UP_RATIO=nan_last(np.full(N, 0.3)), TWD=last_n(30.0, 1, 30.4)), ASOF, CFG)
    assert [sig[k] for k in ("taiex_trend", "volatility", "foreign_fx", "breadth_5d")] == [0, 0, 0, 0]
    assert [raw[k] for k in ("taiex_vs_ma20", "vol20_pct", "foreign_5d", "breadth_5d")] == [None] * 4


def test_compute_regime_lists_the_signals_missing_data():
    sox = np.full(N, 5000.0)
    sox[-1] = np.nan
    r = compute_regime(panel(TAIEX=np.full(N, 20000.0), SOX=sox), ASOF, None, None, None, CFG)
    assert r.missing == ("sox_5d",)
    assert compute_regime(panel(TAIEX=np.full(N, 20000.0)), ASOF, None, None, None, CFG).missing == ()


def test_a_missing_sox_close_does_not_lift_the_cooldown_with_yesterdays_move():
    # the day before jumped 6%; with no close on the as-of day there is no one-day SOX move to override with
    sox = np.full(N, 5000.0)
    sox[-2], sox[-1] = 5300.0, np.nan
    r = compute_regime(panel(TAIEX=np.full(N, 20000.0), SOX=sox), ASOF, "risk_off", 1, -1, CFG)
    assert r.score == 0 and r.suggested == "risk_off"


def test_compute_regime_sums_signals():
    p = panel(TAIEX=ramp(20000, 26000), OTC=last_n(300, 1, 309), SOX=last_n(5000, 1, 5200), UP_RATIO=last_n(0.5, 5, 0.7))
    r = compute_regime(p, ASOF, None, None, None, CFG)
    assert r.score == sum(r.signals.values()) and r.score >= 2 and r.suggested == "risk_on"
