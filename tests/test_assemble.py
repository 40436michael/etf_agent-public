from dataclasses import replace

import pytest

from agent.dplan.assemble import build_dplan
from agent.dplan.model import PlanTooLarge
from agent.ingest.datapack import load_datapack
from agent.risk.simulate import Order, official_target_shares, simulate
from tests.dplan_helpers import FIX, RULES, custom_pack, day1_pack, make_inputs

PRICES = {"2330": 1480.0, "2317": 256.0}


def test_buy_actions_ids_and_formula():
    doc = build_dplan(make_inputs(day1_pack(), {"2330": 80_000, "2317": 300_000}, PRICES), RULES)
    assert [d["action"] for d in doc["decisions"]] == ["BUY", "BUY"]
    for d, o in zip(doc["decisions"], doc["orders"]):
        assert o["side"] == "BUY" and o["decision_ref"] == d["decision_id"]
        assert official_target_shares(d["target_weight"], 1e9, PRICES[d["ticker"]]) == o["shares"]
    for layer, key, p in (("sources", "source_id", "S"), ("observations", "obs_id", "O"),
                          ("inferences", "inf_id", "I"), ("decisions", "decision_id", "D")):
        assert [x[key] for x in doc[layer]] == [f"{p}{i}" for i in range(1, len(doc[layer]) + 1)]
    assert doc["market_view"]["posture"]["net_exposure_intent"] == "increase"


def test_unreferenced_fact_pruned():
    doc = build_dplan(make_inputs(day1_pack(), {"2330": 80_000}, PRICES), RULES)
    statements = [o["statement"] for o in doc["observations"]]
    assert not any("不會被引用" in s for s in statements)
    assert not any(s.startswith("2317") for s in statements)       # 2317 沒有決策，不引用


def test_receivable_only_goes_to_no_trade():    # Review Focus 2
    dp = load_datapack(FIX / "datapack" / "spec_3_1_receivable.json")
    doc = build_dplan(make_inputs(dp, dict(dp.tradable_shares) | {"6669": 0}, dp.prices_from_pack), RULES)
    assert "6669" in [n["ticker"] for n in doc["no_trade_decisions"]]
    assert all(o["ticker"] != "6669" for o in doc["orders"])


def test_null_price_must_hold():                # Review Focus 2
    dp = load_datapack(FIX / "datapack" / "spec_3_1.json")
    holdings = tuple(replace(h, close_price=None) if h.code == "2059" else h for h in dp.holdings)
    dp = replace(dp, holdings=holdings)
    prices = {c: p for c, p in dp.prices_from_pack.items() if c != "2059"}
    targets = dict(dp.tradable_shares) | {"2059": 0}
    with pytest.raises(ValueError, match="2059"):
        build_dplan(make_inputs(dp, targets, prices), RULES)


def test_missing_plan_for_holding_raises():
    dp = load_datapack(FIX / "datapack" / "spec_3_1.json")
    targets = dict(dp.tradable_shares)
    targets.pop("2330")
    with pytest.raises(ValueError, match="coverage: 2330"):
        build_dplan(make_inputs(dp, targets, dp.prices_from_pack), RULES)


def test_funding_for_marks_only_needed_sells():
    # 現金 2%；賣 1101（5%）、賣 1102（1%）、買 1104（5%）→ 只有 1101 被標記
    dp = custom_pack(2_000_000, {"1101": (5_000, 1000.0), "1102": (1_000, 1000.0), "1103": (92_000, 1000.0)})
    prices = {"1101": 1000.0, "1102": 1000.0, "1103": 1000.0, "1104": 1000.0}
    doc = build_dplan(make_inputs(dp, {"1101": 0, "1102": 0, "1103": 92_000, "1104": 5_000}, prices), RULES)
    marked = {d["ticker"] for d in doc["decisions"] if "funding_for" in d}
    assert marked == {"1101"}
    buy_id = next(d["decision_id"] for d in doc["decisions"] if d["ticker"] == "1104")
    assert next(d for d in doc["decisions"] if d["ticker"] == "1101")["funding_for"] == [buy_id]
    lo = doc["market_view"]["posture"]["target_cash_pct_range"][0]
    without = simulate(dp.account.cash, dp.tradable_shares, prices,
                       [Order("1102", "SELL", 1_000), Order("1104", "BUY", 5_000)], 0.001425, 0.003)
    assert without.cash_ratio_after < lo


def test_caps_enforced():
    prices = {f"{1000 + i}": 100.0 for i in range(61)}
    with pytest.raises(PlanTooLarge):
        build_dplan(make_inputs(day1_pack(), {t: 1_000 for t in prices}, prices), RULES)
