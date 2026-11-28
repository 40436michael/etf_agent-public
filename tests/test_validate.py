import copy
import json

from agent.dplan.assemble import build_dplan, write_dplan
from agent.dplan.validate import (check_coverage, check_filename, check_orders, check_post_trade,
                                  check_posture_direction, check_reference_chain, check_schema, check_theme_share,
                                  self_check)
from agent.ingest.datapack import load_datapack
from agent.risk.simulate import lots_for_weight
from agent.universe import load_universe
from tests.dplan_helpers import FIX, RULES, custom_pack, day1_pack, load_example, make_inputs

UNIVERSE = load_universe()
NAV, PRICES = 102_000_000, {"2330": 1480.0, "2891": 42.5, "2454": 1250.0}
CUR = {"2330": 17000}
CORE21 = ["2308", "2317", "3711", "2383", "3037", "2345", "2382", "7769", "6669", "3017", "2059",
          "8046", "3231", "2356", "6515", "3443", "3653", "2368", "3665", "2449", "3661"]


def day1_doc(weights: dict[str, float], price: float = 500.0):
    dp = day1_pack()
    prices = {t: (1480.0 if t == "2330" else price) for t in weights}
    targets = {t: lots_for_weight(w, prices[t], 1e9) * 1000 for t, w in weights.items()}
    return dp, prices, build_dplan(make_inputs(dp, targets, prices), RULES)


def test_team042_passes():
    doc = load_example("D-Plan_TEAM_042_2026-10-28.json")
    assert check_schema(doc) == [] and check_reference_chain(doc) == []
    assert check_orders(doc, NAV, PRICES, CUR) == []
    assert check_posture_direction(doc, NAV, PRICES, CUR) == []      # 淨買 163 萬 ≤ 2% NAV → hold


def test_team043_three_errors():
    doc = load_example("D-Plan_TEAM_043_2026-10-28.json")
    assert [i.code for i in check_reference_chain(doc)] == ["REF_MISSING"]          # D3 → I9
    assert [i.code for i in check_orders(doc, NAV, PRICES, CUR)] == ["ORDER_MISMATCH"]   # 2330 應賣 2000
    assert [i.code for i in check_posture_direction(doc, NAV, PRICES, CUR)] == ["POSTURE_DIRECTION"]


def test_assembled_doc_passes_all(tmp_path):
    dp, prices, doc = day1_doc({"2330": 0.20} | {t: 0.0324 for t in CORE21})
    path = write_dplan(doc, tmp_path)
    assert self_check(doc, dp, prices, UNIVERSE, RULES, 0.70, path) == []


def test_id_format():
    doc = load_example("D-Plan_TEAM_042_2026-10-28.json")
    padded = json.loads(json.dumps(doc).replace('"S1"', '"S01"'))
    assert "ID_FORMAT" in {i.code for i in check_reference_chain(padded)}
    gap = json.loads(json.dumps(doc).replace('"S5"', '"S6"'))
    assert "ID_FORMAT" in {i.code for i in check_reference_chain(gap)}


def test_post_trade():
    dp, prices, doc = day1_doc({"2330": 0.20} | {t: 0.04 for t in CORE21[:18]})
    assert "HOLDINGS_COUNT" in {i.code for i in check_post_trade(doc, dp, prices, RULES)}
    dp, prices, doc = day1_doc({"2330": 0.20, "2308": 0.105} | {t: 0.03 for t in CORE21[1:]})
    assert "WEIGHT_CAP" in {i.code for i in check_post_trade(doc, dp, prices, RULES)}
    dp, prices, doc = day1_doc({"2330": 0.25} | {t: 0.0362 for t in CORE21})
    assert "CASH_BOUNDS" in {i.code for i in check_post_trade(doc, dp, prices, RULES)}


def test_coverage():
    dp = load_datapack(FIX / "datapack" / "spec_3_1.json")
    doc = build_dplan(make_inputs(dp, dict(dp.tradable_shares), dp.prices_from_pack), RULES)
    assert check_coverage(doc, dp) == []
    missing = copy.deepcopy(doc)
    missing["no_trade_decisions"] = [n for n in missing["no_trade_decisions"] if n["ticker"] != "2330"]
    assert {i.code for i in check_coverage(missing, dp)} == {"COVERAGE_MISSING"}
    dup = copy.deepcopy(doc)
    dup["decisions"].append({"decision_id": "D1", "ticker": "2330", "action": "TRIM", "target_weight": 0.1,
                             "inference_refs": ["I1"]})
    assert "COVERAGE_DUPLICATE" in {i.code for i in check_coverage(dup, dp)}


def test_filename(tmp_path):
    _, _, doc = day1_doc({"2330": 0.20} | {t: 0.0324 for t in CORE21})
    good = write_dplan(doc, tmp_path)
    assert check_filename(good, doc) == []
    bad = tmp_path / "D-Plan_TEAM_042_2026-10-28.json"
    bad.write_text(good.read_text(encoding="utf-8"), encoding="utf-8")
    assert [i.code for i in check_filename(bad, doc)] == ["FILENAME"]


def test_theme_share_regular_day_below_floor_must_not_drop():
    hold = {"2330": (135_000, 1480.0), "2891": (9_400_000, 42.5), "2308": (300_000, 1000.0)}   # AI 50%
    dp = custom_pack(1e8, hold)
    prices = {c: p for c, (_, p) in hold.items()}
    keep = build_dplan(make_inputs(dp, {c: n for c, (n, _) in hold.items()}, prices), RULES)
    assert check_theme_share(keep, dp, prices, UNIVERSE, 0.70, RULES) == []
    cut = build_dplan(make_inputs(dp, {"2330": 135_000, "2891": 9_400_000, "2308": 100_000}, prices), RULES)
    assert [i.code for i in check_theme_share(cut, dp, prices, UNIVERSE, 0.70, RULES)] == ["THEME_SHARE"]
