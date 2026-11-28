from dataclasses import replace
from datetime import date

import pytest

from agent.config import load_strategy
from agent.features.baselines import build_baseline
from agent.features.day1 import (day1_context, day1_invest_bounds, day1_invest_fraction, estimate_gap, hot_names,
                                 rescale_to_invest)
from agent.ingest.intl import IntlQuote
from agent.ingest.taifex import FuturesNight
from tests.baseline_helpers import make_ctx

CFG = load_strategy()["day1"]


def test_bounds_and_fraction():
    lo, hi = day1_invest_bounds(0.0, 0.05)
    assert (round(lo, 4), round(hi, 4)) == (0.7895, 0.9510)
    f, _, _ = day1_invest_fraction(0.0, CFG)
    assert round(f, 3) == 0.921                       # 現金約 8%
    f, lo, hi = day1_invest_fraction(None, CFG)
    assert (round(lo, 4), round(hi, 4), round(f, 4)) == (0.8333, 0.9078, 0.8778)   # 現金約 12%


def test_estimate_gap():
    ref = date(2026, 10, 22)
    ftse = IntlQuote("FTW", date(2026, 10, 26), 1030.0, 1000.0, 0.03)
    assert estimate_gap(ftse, ref) == pytest.approx(0.03)
    night = FuturesNight(date(2026, 10, 27), 46234.0, 47158.68, 0.02)
    assert estimate_gap(None, ref, night) == pytest.approx(0.02)
    assert estimate_gap(None, ref, None) is None


def test_day1_context_caps_high_beta():
    ctx = make_ctx()
    assert build_baseline(ctx, "risk_on").high_beta_weight > 0.20          # 平常偏多可以到 45%
    b = build_baseline(day1_context(ctx), "risk_on")
    assert b.high_beta_weight <= 0.20 + 1e-9 and 21 <= len(b.target_shares) <= 24


def test_day1_context_excludes_hot_names():
    ctx = make_ctx()
    feats = dict(ctx.features)
    for c in ("3001", "3004"):                                             # 近 5 日大漲
        feats[c] = replace(feats[c], ret5=0.25)
    ctx = replace(ctx, features=feats)
    assert {"3001", "3004"} <= hot_names(ctx.features, ctx.universe, load_strategy())
    b = build_baseline(day1_context(ctx), "neutral")
    assert "3001" not in b.target_shares and "3004" not in b.target_shares
    assert 21 <= len(b.target_shares) <= 24


def test_rescale():
    w = rescale_to_invest({"2330": 0.21, "3001": 0.5, "3002": 0.25}, 0.88)
    assert sum(w.values()) == pytest.approx(0.88) and w["2330"] / w["3001"] == pytest.approx(0.21 / 0.5)
