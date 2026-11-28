"""Regime score (design §6.2): six signals of −1/0/+1, thresholds, hysteresis and a two-day cooldown.

The volatility signal uses TAIEX 20-day realized volatility, which §6.2 allows instead of TAIFEX VIX.
Missing data scores 0, reports None in `raw` and is listed in `missing`. Every signal needs its series' value on the
as-of day itself, so the day before never stands in for it.
"""
import math
from dataclasses import dataclass
from datetime import date

import pandas as pd

ORDER = {"risk_off": 0, "neutral": 1, "risk_on": 2}
YEAR = 250
NEEDS = {"taiex_trend": "taiex_vs_ma20", "otc_5d": "otc_5d", "sox_5d": "sox_5d", "volatility": "vol20_pct",
         "foreign_fx": "foreign_5d", "breadth_5d": "breadth_5d"}          # the raw value each signal is scored from


@dataclass(frozen=True)
class RegimeResult:
    suggested: str
    score: int
    signals: dict[str, int]
    raw: dict[str, float | None]
    missing: tuple[str, ...] = ()        # signals scored 0 for want of data


def _col(panel: pd.DataFrame, name: str, asof: date) -> pd.Series:
    """The series up to `asof`, gaps dropped; empty when `asof` itself has no value."""
    s = panel.loc[[d for d in panel.index if d <= asof], name] if name in panel.columns else pd.Series(dtype=float)
    if not len(s) or s.index[-1] != asof or pd.isna(s.iloc[-1]):
        return pd.Series(dtype=float)
    return s.dropna().astype(float)


def _chg_on(panel: pd.DataFrame, name: str, asof: date, n: int) -> float | None:
    """The n-day change ending on `asof`; None when that day or the day n rows back has no value. 11/1: the TPEx
    index file came back empty, 10/30 was NaN, and dropping it made 10/29 against 10/20 the "5-day" OTC return."""
    if name not in panel.columns or asof not in panel.index:
        return None
    s = panel.loc[[d for d in panel.index if d <= asof], name]
    if len(s) <= n or pd.isna(s.iloc[-1]) or pd.isna(s.iloc[-1 - n]):
        return None
    return float(s.iloc[-1] / s.iloc[-1 - n] - 1)


def score_signals(panel: pd.DataFrame, asof: date, cfg: dict) -> tuple[dict[str, int], dict[str, float | None]]:
    sig: dict[str, int] = {}
    raw: dict[str, float | None] = {}

    taiex = _col(panel, "TAIEX", asof)
    t = cfg["taiex_trend"]
    ma = taiex.rolling(t["ma"]).mean().dropna()
    if len(ma) > t["slope_days"]:
        gap, slope = float(taiex.iloc[-1] / ma.iloc[-1] - 1), float(ma.iloc[-1] - ma.iloc[-1 - t["slope_days"]])
        raw["taiex_vs_ma20"], raw["ma20_slope"] = gap, slope
        sig["taiex_trend"] = 1 if gap > 0 and slope > 0 else -1 if gap < 0 and slope < 0 else 0
    else:
        raw["taiex_vs_ma20"] = raw["ma20_slope"] = None
        sig["taiex_trend"] = 0

    for name, col, key in (("otc_5d", "OTC", "otc_5d"), ("sox_5d", "SOX", "sox_5d")):
        r = _chg_on(panel, col, asof, 5)
        raw[name] = r
        sig[name] = 0 if r is None else 1 if r > cfg[key]["up"] else -1 if r < cfg[key]["down"] else 0

    v = cfg["volatility"]
    vol = taiex.pct_change().rolling(20).std().dropna() * math.sqrt(252)
    if len(vol) > v["rising_days"]:
        window = vol.iloc[-YEAR:]
        pct = float((window <= vol.iloc[-1]).mean())
        raw["vol20_pct"] = pct
        rising = vol.iloc[-1] > vol.iloc[-1 - v["rising_days"]]
        sig["volatility"] = 1 if pct < v["low_pct"] else -1 if pct > v["high_pct"] and rising else 0
    else:
        raw["vol20_pct"] = None
        sig["volatility"] = 0

    f = cfg["foreign_fx"]
    foreign = _col(panel, "FOREIGN_NET", asof)
    sums = foreign.rolling(5).sum().dropna()
    twd5 = _chg_on(panel, "TWD", asof, 5)
    if len(sums) and twd5 is not None:
        f5 = float(sums.iloc[-1])
        low = float(sums.iloc[-YEAR:].quantile(f["sell_pct"]))
        raw["foreign_5d"], raw["twd_5d"] = f5, twd5
        sig["foreign_fx"] = 1 if f5 > 0 and twd5 < 0 else -1 if f5 <= low and twd5 >= f["twd_weak"] else 0
    else:
        raw["foreign_5d"] = raw["twd_5d"] = None
        sig["foreign_fx"] = 0

    up = _col(panel, "UP_RATIO", asof)
    b = cfg["breadth_5d"]
    if len(up) >= 5:
        avg = float(up.iloc[-5:].mean())
        raw["breadth_5d"] = avg
        sig["breadth_5d"] = 1 if avg > b["up"] else -1 if avg < b["down"] else 0
    else:
        raw["breadth_5d"] = None
        sig["breadth_5d"] = 0
    return sig, raw


def suggest_regime(score: int, prev: str | None, days_since_change: int | None, last_change_dir: int | None,
                   taiex_1d: float | None, sox_1d: float | None, cfg: dict) -> str:
    th = cfg["thresholds"]
    raw = "risk_on" if score >= th["risk_on"] else "risk_off" if score <= th["risk_off"] else "neutral"
    if prev is None:
        return raw
    if prev == "risk_off" and score < cfg["exit_at"]["risk_off"]:
        cand = "risk_off"
    elif prev == "risk_on" and score > cfg["exit_at"]["risk_on"]:
        cand = "risk_on"
    else:
        cand = raw
    if cand != prev and days_since_change is not None and days_since_change < cfg["cooldown_days"] and last_change_dir:
        o = cfg["cooldown_override"]
        override = (taiex_1d is not None and abs(taiex_1d) >= o["taiex_abs"]) or \
                   (sox_1d is not None and abs(sox_1d) >= o["sox_abs"])
        reversing = (1 if ORDER[cand] > ORDER[prev] else -1) == -last_change_dir
        if reversing and not override:
            cand = prev
    return cand


def compute_regime(panel: pd.DataFrame, asof: date, prev: str | None, days_since_change: int | None,
                   last_change_dir: int | None, cfg: dict) -> RegimeResult:
    signals, raw = score_signals(panel, asof, cfg)
    score = sum(signals.values())
    taiex_1d = _chg_on(panel, "TAIEX", asof, 1)
    sox_1d = _chg_on(panel, "SOX", asof, 1)
    missing = tuple(k for k in signals if raw.get(NEEDS[k]) is None)
    return RegimeResult(suggest_regime(score, prev, days_since_change, last_change_dir, taiex_1d, sox_1d, cfg),
                        score, signals, raw, missing)
