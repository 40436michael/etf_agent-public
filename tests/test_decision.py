import json
from pathlib import Path

from agent.config import load_llm
from agent.llm.claude_runner import build_claude_args
from agent.llm.decision import parse_decision
from agent.prompt.schema import decision_schema

VALID = {
    "mode": "prelim",
    "market_view": {"regime": "neutral", "target_cash_bp": 350, "basis_facts": ["mkt.tw"],
                    "logic": "加權指數回檔但市場廣度沒有明顯惡化，維持中性並保留少量現金應對波動。",
                    "counter_evidence": None, "confidence": "mid"},
    "inferences": [{"id": "i1", "facts": ["mkt.tw", "stk.3044"],
                    "logic": "健鼎近 3 月營收年增與加速度都居前，投信持續買超，族群仍有額度，提高權重。",
                    "counter_evidence": None}],
    "overrides": [{"ticker": "3044", "target_weight_bp": 450, "inference_ids": ["i1"], "sell_motive": "none"}],
    "flag_responses": [],
}
LIMITS = dict(fact_keys={"acct", "mkt.tw", "stk.3044"}, tickers={"2330", "3044"}, flag_tickers=set(),
              allowed_regimes=("neutral", "risk_on", "risk_off"), cash_range=(0.02, 0.05))


def test_schema_fits_the_command_line():       # §11：150 檔加約 350 個事實代號
    s = decision_schema("prelim", ["neutral", "risk_off", "risk_on"], (0.015, 0.15),
                        [f"mkt.k{i}" for i in range(12)], [f"stk.{1000 + i}" for i in range(350)],
                        [str(1000 + i) for i in range(150)], [str(1000 + i) for i in range(10)])
    text = json.dumps(s, ensure_ascii=False)
    args = build_claude_args(load_llm(), Path("C:/x/system.md"), s)
    assert len(text) <= 24_000 and sum(len(a) + 3 for a in args) <= 30_000


def test_schema_enums():
    s = decision_schema("prelim", ["neutral", "risk_on"], (0.02, 0.05), ["mkt.tw"], ["mkt.tw", "stk.2330"], ["2330"], [])
    mv = s["properties"]["market_view"]["properties"]
    assert mv["regime"]["enum"] == ["neutral", "risk_on"] and mv["target_cash_bp"]["enum"] == [200, 250, 300, 350, 400, 450, 500]
    bp = s["properties"]["overrides"]["items"]["properties"]["target_weight_bp"]["enum"]
    assert bp[0] == 0 and bp[-1] == 2500 and len(bp) == 51


def test_parse_valid_decision():
    d, errs = parse_decision(VALID, **LIMITS)
    assert errs == [] and d.overrides[0].target_weight == 0.045 and d.confidence == "mid" and d.target_cash == 0.035


def test_parse_rejects_bad_references_and_lengths():
    _, errs = parse_decision(VALID | {"overrides": [dict(VALID["overrides"][0], inference_ids=["i9"])]}, **LIMITS)
    assert "E_REF_FACT" in {e.code for e in errs}
    mv = dict(VALID["market_view"], logic="太短")
    _, errs = parse_decision(VALID | {"market_view": mv}, **LIMITS)
    assert "E_SCHEMA" in {e.code for e in errs}
