"""The 2026-11-11 lag-anchor stability design (docs/superpowers/specs/2026-11-11-lag-anchor-stability-design.md)."""
from dataclasses import replace
from datetime import date
from types import SimpleNamespace as NS

import pytest

from agent.features.baselines import GROUP_MARGIN, _Builder
from agent.features.shortlist import Bench, _thesis_broken, thesis_bench, thesis_broken
from agent.ingest.flows import InstFlow
from tests.test_rank import _lag_world

DAYS3 = [date(2026, 11, 6), date(2026, 11, 9), date(2026, 11, 10)]
UNI = {"2330": NS(is_ai=True), "3661": NS(is_ai=True), "2376": NS(is_ai=True), "8046": NS(is_ai=True),
       "6223": NS(is_ai=True), "1216": NS(is_ai=False)}


def require(condition: bool, message: str) -> None:
    """測試情境本身的前置條件；不成立時直接報錯，不算預期失敗。"""
    if not condition:
        pytest.fail(f"前置條件不成立：{message}")


def feat(ret20, above_ma60=True, prev_close=100.0, sue=None):
    return NS(raw={"sue": sue}, above_ma60=above_ma60, prev_close=prev_close, ret20=ret20)


def selling(*codes):
    return [{c: InstFlow(c, d, -1000, -2000) for c in codes} for d in DAYS3]


# --- §3.1 the thesis tests hold an AI name against its peers ---------------------------------------------------------

def test_the_peers_median_leaves_out_tsmc_and_names_without_a_return():
    feats = {"2330": feat(-0.10), "3661": feat(-0.30), "2376": feat(-0.20), "8046": feat(-0.40),
             "6223": feat(None), "1216": feat(0.05)}
    b = thesis_bench(feats, UNI, -0.134, "2330")
    assert b.taiex == -0.134
    assert abs(b.peers - (-0.30)) < 1e-12                       # median of 3661, 2376, 8046
    assert b.of("3661") == (b.peers, "AI 同業中位數")
    assert b.of("2330") == (-0.134, "加權") and b.of("1216") == (-0.134, "加權")


def test_an_ai_name_falling_with_its_peers_is_not_broken():
    """11/12 prelim: 2376 (−1.73) and 2059 (−0.92) were trimmed as broken while both did better than the AI median."""
    b = Bench(taiex=-0.134, peers=-0.205, ai=frozenset({"2376"}))
    below_line = feat(-0.18, above_ma60=False)
    assert _thesis_broken("2376", below_line, selling("2376"), {}, b) is None
    drawn_down = feat(-0.18, prev_close=80.0)                       # 20% under its entry price
    assert _thesis_broken("2376", drawn_down, [], {"2376": 100.0}, b) is None


def test_an_ai_name_worse_than_its_peers_is_broken_and_says_so():
    b = Bench(taiex=-0.134, peers=-0.205, ai=frozenset({"8046"}))
    why = _thesis_broken("8046", feat(-0.31, above_ma60=False), selling("8046"), {}, b)
    assert why is not None and "AI 同業中位數" in why
    why = _thesis_broken("8046", feat(-0.31, prev_close=80.0), [], {"8046": 100.0}, b)
    assert why is not None and "AI 同業中位數 -20.5%" in why


def test_a_non_ai_name_and_tsmc_are_held_against_the_taiex():
    b = Bench(taiex=-0.134, peers=-0.205, ai=frozenset({"3661"}))
    # −15% beats the AI median but lags the TAIEX: broken for a name compared with the TAIEX
    assert _thesis_broken("1216", feat(-0.15, above_ma60=False), selling("1216"), {}, b) is not None
    assert _thesis_broken("2330", feat(-0.104, above_ma60=False), selling("2330"), {}, b) is None   # beats −13.4%


def test_below_the_line_with_net_selling_needs_the_return_to_lag_too():
    b = Bench(taiex=-0.134)
    assert _thesis_broken("1216", feat(-0.05, above_ma60=False), selling("1216"), {}, b) is None


def test_without_a_comparison_the_line_test_works_as_before():
    """No TAIEX close on the as-of day (and no peers): the 60-day-line test does not wait for a return to compare."""
    assert _thesis_broken("1216", feat(-0.05, above_ma60=False), selling("1216"), {}, Bench(None)) is not None
    assert _thesis_broken("1216", feat(None, above_ma60=False), selling("1216"), {}, Bench(-0.134)) is not None


def test_the_revenue_test_is_unchanged():
    b = Bench(taiex=-0.134, peers=-0.205, ai=frozenset({"3661"}))
    assert _thesis_broken("3661", feat(0.10, sue=-1.2), [], {}, b) is not None


def test_thesis_broken_uses_the_bench_for_every_name():
    feats = {"3661": feat(-0.25, above_ma60=False), "8046": feat(-0.40, above_ma60=False),
             "2376": feat(-0.20), "1216": feat(-0.20, above_ma60=False)}
    b = Bench(taiex=-0.134, peers=-0.30, ai=frozenset({"3661", "8046", "2376"}))
    assert thesis_broken(set(feats), feats, selling(*feats), {}, b) == {"8046", "1216"}


# --- §3.2 a held core in the top 18 keeps its slot (lag mode, ordinary days) -----------------------------------------

@pytest.fixture(scope="module")
def lag_day(tmp_path_factory):
    """An ordinary lag day: 10/28 is the first lag day, the rebuild, so the rebuild is turned off."""
    from agent.day import prepare_day, without_rebuild
    from tests.world_helpers import NOW
    with pytest.MonkeyPatch.context() as mp:
        paths, fetchers, lagging = _lag_world(tmp_path_factory.mktemp("lag"), mp)
        day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    assert day.rank.mode == "lag"
    return without_rebuild(day)


@pytest.fixture(scope="module")
def lag_ctx(lag_day):
    return lag_day.ctx


def _holding(ctx, w0, regime="neutral"):
    """A builder whose book holds only TSMC and `w0` before the day's trades."""
    b = _Builder(ctx, regime)
    b.w0 = dict.fromkeys(b.w0, 0.0) | {"2330": b.w0["2330"]} | w0
    return b


def _cores(b):
    _, roles = b.ideal()
    return {c for c, r in roles.items() if r == "core"}


def test_the_lag_overlay_carries_the_core_keep_rule():
    from agent.config import load_strategy
    from agent.features.rank import rank_overlay
    S = load_strategy()
    assert rank_overlay(S, "lag")["structure"]["core_keep"] == {"min_weight": 0.03, "max_rank": 18}
    assert "core_keep" not in rank_overlay(S, "near")["structure"]
    assert "core_keep" not in rank_overlay(S, "lead")["structure"]


def test_a_held_core_ranked_13_keeps_its_slot(lag_ctx):
    b = _holding(lag_ctx, {})
    x = b.ranked[12]
    require(x not in _cores(b), "unheld, the 13th name is not a core")
    assert x in _cores(_holding(lag_ctx, {x: 0.05}))


def test_a_holding_ranked_19_does_not_keep_a_slot(lag_ctx):
    x = _holding(lag_ctx, {}).ranked[18]
    assert x not in _cores(_holding(lag_ctx, {x: 0.05}))


def test_a_holding_under_3_percent_does_not_keep_a_slot(lag_ctx):
    x = _holding(lag_ctx, {}).ranked[12]
    assert x not in _cores(_holding(lag_ctx, {x: 0.025}))
    assert x in _cores(_holding(lag_ctx, {x: 0.03}))


def test_held_cores_take_their_group_room_first(lag_ctx):
    """The server ODM names 2376, 2059 and 4938 no longer swap with each other on small rank changes."""
    b = _holding(lag_ctx, {})
    lo, gcap = b.S["structure"]["core_weight"][0], b._group_cap() - GROUP_MARGIN
    g = b.U[b.ranked[0]].theme_group
    members = [c for c in b.ranked[:18] if b.U[c].theme_group == g]
    require(len(members) >= 3 and int(gcap / lo + 1e-9) == 2, "a group with 3 names in the top 18 and room for 2 cores")
    held = members[-1]
    got = _cores(_holding(lag_ctx, {held: 0.05}))
    assert {c for c in got if b.U[c].theme_group == g} == {held, members[0]}


def test_new_names_fill_the_free_slots_best_ranked_first(lag_ctx):
    b = _holding(lag_ctx, {})
    before = sorted(_cores(b), key=b.ranks.get)
    groups = {b.U[c].theme_group for c in before}
    x = next((c for c in b.ranked[9:18] if b.U[c].theme_group not in groups and not b._hb(c)), None)
    require(x is not None and len(before) == 9, "a non-high-beta name ranked 10-18 outside the cores' groups")
    assert _cores(_holding(lag_ctx, {x: 0.05})) == set(before[:8]) | {x}


def test_a_held_core_whose_thesis_broke_does_not_keep_its_slot(lag_ctx):
    x = _holding(lag_ctx, {}).ranked[12]
    assert x not in _cores(_holding(replace(lag_ctx, thesis_broken={x}), {x: 0.05}))


def test_the_rebuild_day_does_not_keep_held_cores(lag_ctx):
    x = _holding(lag_ctx, {}).ranked[12]
    assert x not in _cores(_holding(replace(lag_ctx, rebuild=True), {x: 0.05}))


# --- §3.3 the packet says how much turnover the anchor leaves -------------------------------------------------------

def test_the_turnover_line_reads_the_numbers():
    from agent.dplan.merge import AnchorTurnover
    from agent.prompt.build import turnover_line
    line = turnover_line(AnchorTurnover(0.137, 0.15, 0.0719, ((0.015, 0.15, 0.056, 0.052), (0.03, 0.15, 0.039, 0.058))),
                         "偏空")
    assert "錨點換手 13.7%（整張計，合規交易不算），今天上限 15%，剩 1.3%" in line
    assert "錨點的現金 7.19%" in line
    assert "調到 1.5% → 合併後現金 5.20%、換手 15.0%、機械修正 5.6%" in line
    assert "調到 3.0% → 合併後現金 5.80%、換手 15.0%、機械修正 3.9%" in line
    assert "超過 5% 就不通過" in line


def test_an_anchor_over_its_cap_leaves_nothing():
    from agent.dplan.merge import AnchorTurnover
    from agent.prompt.build import turnover_line
    assert "剩 0.0%" in turnover_line(AnchorTurnover(0.16, 0.15, 0.05, ()), "偏空")


def _current_w(day):
    price = day.dp.prices_from_pack | day.prev_close
    return {c: n * price.get(c, 0.0) / day.dp.account.nav_tradable for c, n in day.dp.tradable_shares.items()}


def test_the_anchor_turnover_is_what_the_merge_counts(lag_day):
    """A decision that changes nothing and keeps the anchor's own cash trades exactly the anchor's turnover."""
    from agent.dplan.merge import anchor_turnover, lot_turnover, merge_decision
    from agent.features.baselines import turnover_cap
    from agent.llm.decision import Decision
    reg = lag_day.regime.suggested
    base = lag_day.baselines[reg]
    cap = turnover_cap(lag_day.strategy, reg, lag_day.trade_date, lag_day.changed, False, False)
    t = anchor_turnover(lag_day.ctx, base.weights, base.compliance, _current_w(lag_day), cap, (0.015, 0.03), reg,
                        lag_day.mode)
    assert t.cap == cap and t.anchor_cash == pytest.approx(1 - sum(base.weights.values()))
    assert t.used == pytest.approx(lot_turnover(lag_day.ctx, base.weights, base.compliance))
    same = Decision(lag_day.mode, reg, t.anchor_cash, (), "", None, "mid", (), (), ())
    m = merge_decision(lag_day.ctx, base.weights, base.compliance, same, _current_w(lag_day), cap)
    assert lot_turnover(lag_day.ctx, m.final_weights, base.compliance) == pytest.approx(t.used, abs=1e-6)
    assert [x for x, *_ in t.cash] == [0.015, 0.03]
    for x, turnover, l1, cash in t.cash:
        m = merge_decision(lag_day.ctx, base.weights, base.compliance, replace(same, target_cash=x), _current_w(lag_day),
                           cap)
        assert turnover == pytest.approx(lot_turnover(lag_day.ctx, m.final_weights, base.compliance))
        assert l1 == pytest.approx(m.mechanical_l1) and cash == pytest.approx(1 - sum(m.final_weights.values()))


def test_the_lag_packet_carries_the_turnover_line(lag_day):
    from agent.llm_stage import run_llm_version
    from tests.llm_helpers import FakeRunner, decision_for, ok
    runner = FakeRunner([ok(decision_for(lag_day))] * 4)
    run_llm_version(lag_day, None, runner=runner)
    assert "- 換手額度（" in runner.calls[0]["user_input"] and "錨點換手 " in runner.calls[0]["user_input"]


def test_the_near_packet_has_no_turnover_line(tmp_path):
    from agent.day import prepare_day
    from agent.llm_stage import run_llm_version
    from tests.llm_helpers import FakeRunner, decision_for, ok
    from tests.world_helpers import NOW, fixture_fetchers, run_day1, write_day2_pack
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    day = prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    require(day.rank is None or day.rank.mode != "lag", "a day outside the lag mode")
    runner = FakeRunner([ok(decision_for(day))] * 4)
    run_llm_version(day, None, runner=runner)
    assert "- 換手額度（" not in runner.calls[0]["user_input"]


def test_a_failing_turnover_line_leaves_the_packet_without_it(lag_day, monkeypatch):
    """The line is advice: an error computing it must not cost the night its LLM version."""
    import agent.llm_stage as stage
    from tests.llm_helpers import FakeRunner, decision_for, ok

    def boom(*a, **k):
        raise ZeroDivisionError("test")
    monkeypatch.setattr(stage, "anchor_turnover", boom)
    runner = FakeRunner([ok(decision_for(lag_day))] * 4)
    out = stage.run_llm_version(lag_day, None, runner=runner)
    assert runner.calls, out.error_kind
    assert "- 換手額度（" not in runner.calls[0]["user_input"]


# --- the 11/14 odds study (Fable, research/top6-odds): a wider lag book -------------------------------------------------

def test_the_lag_book_takes_the_odds_study(lag_ctx):
    """Ten days left, P(top 6) 0.5-3.5% for every structure, higher the more the book moves with the AI names: the
    high-volatility cap goes from 7% to 9% (8 of 9 cores sat at 7%) and TSMC from 12-14% to 5-6% (the user, 11/14)."""
    from agent.config import load_strategy
    lag = load_strategy()["rank_rule"]["lag"]
    assert lag["high_vol_cap"] == 0.09 and lag["tsmc"] == [0.05, 0.06]
    ideal, roles = _Builder(lag_ctx, "neutral").ideal()
    assert 0.05 - 1e-9 <= ideal["2330"] <= 0.06 + 1e-9
    cores = [c for c, r in roles.items() if r == "core"]
    assert cores and all(ideal[c] <= 0.09 + 1e-9 for c in cores)
    assert 0.015 - 1e-9 <= 1 - sum(ideal.values()) <= 0.03 + 1e-9
