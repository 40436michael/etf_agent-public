from dataclasses import replace
from datetime import date

from agent.features.shortlist import (Bench, bucket_usage, build_shortlist, constraint_rows, holding_flags)
from agent.ingest.flows import InstFlow
from agent.risk.active_share import EtfTop
from tests.baseline_helpers import RULES, STRATEGY, make_env

UNI, FEATS, _ = make_env()
RANKS = {c: i + 1 for i, c in enumerate(sorted((c for c in UNI if UNI[c].is_ai and c != "2330"),
                                               key=lambda c: -FEATS[c].scores["neutral"]))}
LONG = dict.fromkeys(UNI, 10)
TRADABLE = set(UNI)
DAYS3 = [date(2026, 10, 23), date(2026, 10, 26), date(2026, 10, 27)]


def kinds(flags, ticker):
    return {f.kind for f in flags if f.ticker == ticker}


def test_shortlist_sizes_and_filters():
    ranked = sorted((c for c in UNI if UNI[c].is_ai and c != "2330"), key=lambda c: -FEATS[c].scores["neutral"])
    s = build_shortlist(FEATS, UNI, ranked, {"3001"}, frozenset({"3003"}), STRATEGY)
    assert len(s.ai) <= 30 and "3003" not in s.ai and "3002" in s.ai     # 3002 均成交 2 億，夠當尾端
    assert len(s.defensive) <= 10 and "2901" not in s.defensive          # 2901 均成交 500 萬
    assert s.held == ("3001",) and set(s.all) >= set(s.ai) | set(s.defensive)


def test_near_cap_flag_but_not_over_cap():
    flags = holding_flags({"3001": 0.096, "3004": 0.106}, FEATS, RANKS, LONG, TRADABLE, [], {}, Bench(None), [], STRATEGY)
    assert ("3001", "near_cap") in {(f.ticker, f.kind) for f in flags}
    assert ("3004", "near_cap") not in {(f.ticker, f.kind) for f in flags}


def test_thesis_broken_rules():
    feats = dict(FEATS)
    feats["3001"] = replace(FEATS["3001"], raw=dict(FEATS["3001"].raw, sue=-1.2))
    feats["3002"] = replace(FEATS["3002"], above_ma60=False, ret20=-0.05)          # 也落後加權 −2%
    feats["3003"] = replace(FEATS["3003"], prev_close=84.0, ret20=-0.08)           # 建倉 100 → 跌 16%
    selling = [{"3002": InstFlow("3002", d, -1000, -2000)} for d in DAYS3]
    held = {"3001": 0.05, "3002": 0.05, "3003": 0.03, "3004": 0.05}
    flags = holding_flags(held, feats, RANKS, LONG, TRADABLE, selling, {"3003": 100.0}, Bench(-0.02), [], STRATEGY)
    assert all("thesis_broken" in kinds(flags, c) for c in ("3001", "3002", "3003"))
    assert "thesis_broken" not in kinds(flags, "3004")
    calm = holding_flags(held, FEATS, RANKS, LONG, TRADABLE, selling[:2], {"3003": 100.0}, Bench(-0.10), [], STRATEGY)
    assert not any("thesis_broken" in kinds(calm, c) for c in held)           # 只 2 天淨賣超、跌幅不到 15%


def test_min_hold_sell_signal_and_no_price():
    flags = holding_flags({"3031": 0.01, "3005": 0.03}, FEATS, RANKS, {"3031": 2, "3005": 10},
                          TRADABLE - {"3005"}, [], {}, Bench(None), [], STRATEGY)
    assert "min_hold_sell_signal" in kinds(flags, "3031") and "no_price" in kinds(flags, "3005")


def test_active_share_driver_picks_the_biggest_overlap():
    held = {"2330": 0.21, "3001": 0.08, "3002": 0.04} | {f"{3010 + i}": 0.03 for i in range(12)}
    clone = EtfTop("00981A", date(2026, 10, 27), dict(held))
    flags = holding_flags(held, FEATS, RANKS, LONG, TRADABLE, [], {}, Bench(None), [clone], STRATEGY)
    assert {f.ticker for f in flags if f.kind == "active_share_driver"} == {"3001"}


def test_constraint_rows_and_buckets():
    rows = {r.ticker: r for r in constraint_rows(["2330", "3005"], {"2330": 0.20, "3005": 0.03}, FEATS, UNI, STRATEGY, RULES)}
    assert rows["2330"].add_cap == 0.235 and abs(rows["2330"].room - 0.035) < 1e-9
    assert rows["3005"].vol_cap == 0.04 and abs(rows["3005"].room - 0.01) < 1e-9     # 20 日波動 65%
    usage = bucket_usage({"3001": 0.05, "3010": 0.05}, FEATS, UNI, STRATEGY, "neutral")
    assert usage["high_beta"][1] == 0.35
