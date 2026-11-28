"""Beta, volatility and traded-value statistics from daily series."""
import math

import numpy as np
import pandas as pd


def daily_returns(s: pd.Series) -> pd.Series:
    return s.astype(float).pct_change().iloc[1:]


def beta(stock_ret: pd.Series, mkt_ret: pd.Series, window: int, min_obs: int) -> float | None:
    df = pd.concat([stock_ret, mkt_ret], axis=1).dropna().iloc[-window:]
    if len(df) < min_obs:
        return None
    var = float(df.iloc[:, 1].var(ddof=1))
    if not var > 0:
        return None
    return float(np.cov(df.iloc[:, 0], df.iloc[:, 1], ddof=1)[0, 1] / var)


def blended_beta(b1y: float | None, b120: float | None, shrink: float = 0.67) -> float | None:
    """Mean of the available betas, shrunk toward 1: shrink × b + (1 − shrink)."""
    vals = [b for b in (b1y, b120) if b is not None]
    if not vals:
        return None
    return shrink * sum(vals) / len(vals) + (1 - shrink)


def vol20(ret: pd.Series) -> float | None:
    r = ret.dropna().iloc[-20:]
    if len(r) < 20:
        return None
    return float(r.std(ddof=1) * math.sqrt(252))


def adv20(value: pd.Series) -> float | None:
    v = value.dropna().iloc[-20:]
    if len(v) < 15:
        return None
    return float(v.mean())
