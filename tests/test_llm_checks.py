from agent.config import load_strategy
from agent.dplan.model import Fact
from agent.features.shortlist import HoldingFlag
from agent.llm.decision import Decision, FlagResponse, Override
from agent.risk.llm_checks import budget_for, check_flags, check_tilt, number_warnings

B = budget_for(load_strategy(), "prelim", False, "mid")
SHORT = {"2330", "3001", "3002"}


def decision(**fields) -> Decision:
    base = dict(mode="prelim", regime="neutral", target_cash=0.035, basis_facts=("mkt.tw",),
                logic="測試用的市場判斷，至少二十個字的內容。", counter_evidence=None, confidence="mid",
                inferences=(), overrides=(), flag_responses=())
    return Decision(**(base | fields))


def test_budget_values_and_low_confidence():
    assert (B.budget, B.per_name, B.tsmc_per_name, B.max_new, B.max_drop) == (0.16, 0.03, 0.02, 3, 3)
    assert budget_for(load_strategy(), "prelim", False, "low").budget == 0.08
    assert budget_for(load_strategy(), "prelim", True, "mid").max_new == 4
    assert budget_for(load_strategy(), "morning_same", False, "mid").budget == 0.08


def test_tilt_limits():
    anchor = {"2330": 0.21, "3001": 0.06, "3002": 0.05}
    assert check_tilt(anchor, anchor | {"3001": 0.08}, B, SHORT, "2330") == []
    assert {e.code for e in check_tilt(anchor, anchor | {"3001": 0.10}, B, SHORT, "2330")} == {"E_TILT"}    # 單檔 4 個百分點
    assert check_tilt(anchor, anchor | {"2330": 0.235}, B, SHORT, "2330")                                  # 台積電 2.5 個百分點
    assert check_tilt(anchor, anchor | {"9999": 0.01}, B, SHORT, "2330")                                   # 不在短名單


def test_flags_must_be_answered():
    flags = [HoldingFlag("3001", "near_cap", "9.6%")]
    assert {e.code for e in check_flags(flags, decision(flag_responses=()))} == {"E_FLAG_UNANSWERED"}
    assert check_flags(flags, decision(flag_responses=(FlagResponse("3001", "keep", ("i1",)),))) == []
    assert check_flags(flags, decision(flag_responses=(FlagResponse("3001", "override", ("i1",)),)))      # 沒有 override
    with_override = decision(flag_responses=(FlagResponse("3001", "override", ("i1",)),),
                             overrides=(Override("3001", 0.08, ("i1",), "none"),))
    assert check_flags(flags, with_override) == []


def test_number_warnings():
    facts = {"stk.3044": Fact("stk.3044", ("s",), "3044 健鼎：近 3 月營收年增 +58.3%", {"rev_yoy3m_pct": 58.3035})}
    assert number_warnings([("健鼎近 3 月營收年增 58.3%，20 日線之上", ("stk.3044",))], facts, set()) == []
    assert len(number_warnings([("健鼎營收年增 60%", ("stk.3044",))], facts, set())) == 1


def test_keep_must_leave_the_shares_unchanged():
    flags = [HoldingFlag("3001", "thesis_broken", "跌破 60 日線")]
    keep = decision(flag_responses=(FlagResponse("3001", "keep", ("i1",)),))
    assert check_flags(flags, keep, moved={}) == []
    assert {e.code for e in check_flags(flags, keep, moved={"3001": 0.06})} == {"E_FLAG_KEEP"}
