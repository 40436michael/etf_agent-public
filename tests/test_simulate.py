import random

from agent.risk.simulate import (Order, derive_orders, lot_midpoint_weight, lots_for_weight,
                                 official_target_shares, simulate)


def test_official_formula_matches_examples():          # TEAM_042／043 範例的推導
    assert official_target_shares(0.23, 102_000_000, 1480) == 15_000
    assert official_target_shares(0.045, 102_000_000, 42.5) == 108_000
    assert official_target_shares(0.03, 102_000_000, 1250) == 2_000


def test_lot_midpoint_property():                      # Review Focus 3
    rng = random.Random(42)
    for _ in range(5000):
        p = round(rng.uniform(10, 20000), 2)
        nav = rng.uniform(5e8, 1.5e9)
        k = rng.randint(0, 2000)
        assert official_target_shares(lot_midpoint_weight(k, p, nav), nav, p) == k * 1000


def test_lots_for_weight_respects_cap():
    assert lots_for_weight(0.0905, 1000.0, 1e9) == 91
    assert lots_for_weight(0.0905, 1000.0, 1e9, cap=0.09) == 90


def test_derive_orders():
    assert derive_orders({"2330": 15000, "2891": 108000}, {"2330": 17000}) == [
        Order("2330", "SELL", 2000), Order("2891", "BUY", 108000)]


def test_simulate_costs():
    r = simulate(7_000_000, {"2330": 17000}, {"2330": 1480.0, "2891": 42.5},
                 [Order("2330", "SELL", 2000), Order("2891", "BUY", 108000)], 0.001425, 0.003)
    assert (r.buy_value, r.sell_value) == (4_590_000, 2_960_000)
    assert round(r.fees, 2) == 10758.75 and round(r.taxes, 2) == 8880.0
    assert round(r.cash_after, 2) == 5_350_361.25
    assert r.shares_after == {"2330": 15000, "2891": 108000} and r.holdings_count_after == 2
