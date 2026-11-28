import copy
import json
import math
import statistics
from datetime import date, timedelta

import pytest

from agent.config import load_rules, load_strategy
from agent.features.rank import (RankState, board_marks, load_boards, parse_ranking, previous_rank_mode, rank_overlay,
                                 rank_state)
from agent.ingest.intl import IntlQuote

S, R = load_strategy(), load_rules()
CFG = S["rank_rule"]
DAYS = [date.fromisoformat(str(d)) for d in R["trading_days"]]
CTX = {"team": {"id": 210, "name": "TEAM_11291", "group": "student"}}


def board(our: float, others: list[float], other_group: list[float] = ()) -> dict:
    rows = [{"rank": 0, "team": {"id": 210, "name": "TEAM_11291", "group": "student"}, "nav": our}]
    rows += [{"rank": 0, "team": {"id": 300 + i, "name": f"T{i}", "group": "student"}, "nav": v} for i, v in enumerate(others)]
    rows += [{"rank": 0, "team": {"id": 900 + i, "name": f"P{i}", "group": "open"}, "nav": v} for i, v in enumerate(other_group)]
    return {"context": CTX, "results": rows}


def test_parse_finds_us_and_the_sixth_in_our_group():
    payload = board(1.00e9, [1.10e9, 1.09e9, 1.08e9, 1.07e9, 1.06e9, 1.05e9, 0.99e9], other_group=[2e9, 2e9])
    assert parse_ranking(payload, CFG["group_cut"]) == (1.00e9, 1.05e9)


def test_parse_reads_flat_rows_too():
    rows = [{"team_name": "TEAM_11291", "group": "student", "nav": 1.0e9}] + \
           [{"team_name": f"T{i}", "group": "student", "nav": 1.0e9 + i * 1e7} for i in range(1, 7)]
    assert parse_ranking({"context": CTX, "results": rows}, 6) == (1.0e9, 1.01e9)


def real_board(our: float, students: list[float], society: list[float] = (), day: str = "2026-10-27") -> dict:
    """What PortalSession.ranking() returns, in the shape the portal served on 10/27 (every page merged)."""
    teams = [("TEAM_11291", "student", our)] + [(f"TEAM_2{i:04d}", "student", v) for i, v in enumerate(students)]         + [(f"TEAM_3{i:04d}", "society", v) for i, v in enumerate(society)]
    teams.sort(key=lambda t: -t[2])
    seen, rows = {}, []
    for i, (team, group, aum) in enumerate(teams):
        seen[group] = seen.get(group, 0) + 1
        rows.append({"team": team, "group": group, "rank": i + 1, "prev_rank": None, "group_rank": seen[group],
                     "prev_group_rank": None, "cum_return": round((aum / 1e9 - 1) * 100, 4), "day_return": 0.0,
                     "aum": aum})
    ctx = {"team": {"id": 210, "name": "TEAM_11291", "fund_code": "F210", "group": "student", "member_count": 3,
                    "status": "active"}}
    return {"context": ctx, "meta": {"as_of": f"{day}T08:23:18Z", "date": day, "day": 1, "total_days": 24,
                                     "groups": seen}, "results": rows}


def test_parse_reads_the_board_the_portal_serves():
    payload = real_board(0.994e9, [1.0018e9, 1.0015e9, 1.0013e9, 1.0011e9, 1.0009e9, 1.0008e9, 0.999e9],
                         society=[1.002e9, 1.0019e9])
    assert parse_ranking(payload, CFG["group_cut"]) == (0.994e9, 1.0008e9)


def test_a_board_still_on_an_older_day_leaves_the_strategy_alone():
    trade = date(2026, 11, 9)
    settled = max(d for d in DAYS if d < trade)                   # the board should show this day's close
    rows = [1.10e9] * 5 + [1.08e9]
    stale = rank_state(real_board(1.00e9, rows, day="2026-11-05"), [], DAYS, trade, CFG)
    assert stale.mode == "near" and stale.z is None and stale.our_nav is None and "2026-11-05" in stale.note
    fresh = rank_state(real_board(1.00e9, rows, day=str(settled)), [], DAYS, trade, CFG)
    assert fresh.mode == "lag" and fresh.our_nav == 1.00e9 and fresh.nav6 == 1.08e9


def test_an_unreadable_board_parses_to_none():
    assert parse_ranking({"context": CTX, "results": [{"x": 1}]}, 6) is None


def test_the_tracking_error_starts_from_the_simulated_spread():
    """docs/research/contest-strategies-2026-10-27.md: in 140 past 24-day windows, 354 portfolios of 20-30 names
    trailed the 6th-place level by 0.46-0.52% a day (0.62-0.72% in the last 12 months); 1.2% halved every z."""
    assert CFG["te_daily"] == 0.007


def test_z_and_the_three_modes():
    """The gap to today's 6th place, as before 11/2 (project_hurdle off)."""
    cfg = dict(CFG, project_hurdle=False)
    trade = date(2026, 11, 9)                                    # 15 trading days left including 11/9
    remaining = sum(1 for d in DAYS if d >= trade)
    behind = rank_state(board(1.00e9, [1.10e9] * 5 + [1.08e9]), [], DAYS, trade, cfg)
    assert behind.remaining == remaining == 15
    assert math.isclose(behind.z, 0.08 / (CFG["te_daily"] * math.sqrt(15))) and behind.mode == "lag"
    assert behind.need is None
    assert rank_state(board(1.00e9, [1.10e9] * 5 + [1.01e9]), [], DAYS, trade, cfg).mode == "near"
    assert rank_state(board(1.10e9, [1.12e9] * 4 + [1.00e9] * 2), [], DAYS, trade, cfg).mode == "lead"   # 5th, 6th far behind


def test_lag_holds_until_the_6th_place_is_caught():
    """11/3 lag offense §3.3: in at z > 1.5. From 11/13 out only below 0 (the user's 11/12 decision): leaving while
    still behind turns the book defensive when it needs variance (11/12 analysis: about 31% → 3-13% at z 0.5)."""
    cfg = dict(CFG, project_hurdle=False)
    trade = date(2026, 11, 9)                                    # 15 left: z = gap / (0.007 × √15)
    one = board(1.00e9, [1.10e9] * 5 + [1.0271e9])              # z ≈ 1.0
    assert rank_state(one, [], DAYS, trade, cfg).mode == "near"
    assert rank_state(one, [], DAYS, trade, cfg, prev_mode="lag").mode == "lag"
    low = board(1.00e9, [1.10e9] * 5 + [1.0108e9])              # z ≈ 0.4: still behind, stays
    s = rank_state(low, [], DAYS, trade, cfg, prev_mode="lag")
    assert s.z == pytest.approx(0.4, abs=0.01) and s.mode == "lag"
    ahead = board(1.00e9, [1.10e9] * 4 + [0.995e9] * 2)         # 5th, z ≈ −0.18: ahead of the 6th place, out
    s = rank_state(ahead, [], DAYS, trade, cfg, prev_mode="lag")
    assert s.z < 0 and s.mode == "near"


def test_an_unreadable_board_keeps_the_lag_mode():
    s = rank_state(None, [], DAYS, date(2026, 11, 9), CFG, prev_mode="lag")
    assert s.mode == "lag" and s.note and s.z is None
    stale = board(1.00e9, [1.10e9] * 6) | {"meta": {"date": "2026-11-05"}}
    assert rank_state(stale, [], DAYS, date(2026, 11, 9), CFG, asof=date(2026, 11, 6), prev_mode="lag").mode == "lag"


def test_previous_rank_mode_reads_the_last_record():
    assert previous_rank_mode([{"rank": {"mode": "near"}}, {"status": "ok"}, {"rank": {"mode": "lag"}}]) == "lag"
    assert previous_rank_mode([{"rank": {"mode": "lag"}}, {"rank": None}]) == "lag"
    assert previous_rank_mode([]) is None


def test_z_aims_at_where_the_sixth_place_will_be_at_the_end():
    """optimization-2026-10-31: the 6th place's lead over the median grows about as √days (10/27 simulation), so the
    target is that lead projected to day 24 plus our gap to the median. 11/1's board: z 1.21 → 2.11."""
    trade = date(2026, 11, 9)                                    # 9 trading days settled, 15 left
    # 13 students: five at +10%, the 6th at +4%, the median (us among four) at 0%, three below
    payload = board(1.00e9, [1.10e9] * 5 + [1.04e9] + [1.00e9] * 3 + [0.98e9] * 3)
    s = rank_state(payload, [], DAYS, trade, CFG)
    need = 0.04 * math.sqrt(24 / 9)
    assert CFG["project_hurdle"] and s.need == pytest.approx(need)
    assert s.z == pytest.approx(need / (CFG["te_daily"] * math.sqrt(15))) and s.mode == "lag"
    assert rank_state(payload, [], DAYS, trade, dict(CFG, project_hurdle=False)).mode == "near"     # 0.04 alone: z 1.48


def test_behind_the_median_the_gap_to_it_adds_to_the_projected_lead():
    trade = date(2026, 11, 9)
    payload = board(0.97e9, [1.10e9] * 5 + [1.04e9] + [1.00e9] * 4 + [0.98e9] * 2)       # median 1.00, us 3% below it
    s = rank_state(payload, [], DAYS, trade, CFG)
    assert s.need == pytest.approx(0.04 / 0.97 * math.sqrt(24 / 9) + 0.03 / 0.97)


def test_the_rule_starts_in_week_two_and_falls_back_quietly():
    assert rank_state(board(1.00e9, [1.10e9] * 6), [], DAYS, date(2026, 10, 30), CFG).mode == "off"
    s = rank_state(None, [], DAYS, date(2026, 11, 2), CFG)
    assert s.mode == "near" and s.note


def six_ahead(nav6: float) -> list[float]:
    """Six other students, the lowest of them at nav6."""
    return [nav6 + 1e6 * k for k in range(5, -1, -1)]


def test_tracking_error_comes_from_the_kept_boards_including_those_before_the_rule_started():
    trade = date(2026, 11, 16)
    days = [d for d in DAYS if d < trade]                         # 10/27 to 11/13: four of them before the 11/2 start
    marks = [(0.9e9 * (1 + 0.002 * i), 1.05e9 * (1 + 0.004 * i * (-1) ** i)) for i in range(len(days))]
    boards = [real_board(our, six_ahead(nav6), day=str(d)) for (our, nav6), d in zip(marks, days)]
    s = rank_state(boards[-1], boards, DAYS, trade, CFG)
    diffs = [(a2 / a1 - 1) - (b2 / b1 - 1) for (a1, b1), (a2, b2) in zip(marks, marks[1:])]
    assert len(days) == 14 and s.te == pytest.approx(statistics.stdev(diffs))
    assert rank_state(boards[-1], boards[-5:], DAYS, trade, CFG).te == CFG["te_daily"]     # too few days yet


def test_a_board_read_twice_for_one_day_counts_once():
    first, later = real_board(0.90e9, six_ahead(1.0e9), day="2026-10-28"), real_board(0.91e9, six_ahead(1.0e9), day="2026-10-28")
    assert board_marks([real_board(0.90e9, six_ahead(1.0e9)), first, later], 6) ==         {"2026-10-27": (0.90e9, 1.0e9), "2026-10-28": (0.91e9, 1.0e9)}


def test_kept_boards_load_in_time_order_and_a_broken_file_is_skipped(tmp_path):
    (tmp_path / "20261028-193016.json").write_text(json.dumps(real_board(0.91e9, six_ahead(1e9), day="2026-10-28")),
                                                  encoding="utf-8")
    (tmp_path / "20261027-193018.json").write_text(json.dumps(real_board(0.90e9, six_ahead(1e9))), encoding="utf-8")
    (tmp_path / "20261029-193020.json").write_text("{not json", encoding="utf-8")
    assert [b["meta"]["date"] for b in load_boards(tmp_path)] == ["2026-10-27", "2026-10-28"]
    assert load_boards(tmp_path / "missing") == []


def test_lag_overlay():
    o = rank_overlay(S, "lag")
    assert o["top10_min"] == S["top10_min"] and o["structure"]["core_count"] == [8, 9]
    assert o["structure"]["core_weight"] == [0.07, 0.09] and o["active_share"]["min_diff_names"] == 6
    assert o["structure"]["tail_fixed"] == 0.008 and "tail_fixed" not in S["structure"]
    # 11/3 lag offense (docs/superpowers/specs/2026-11-03-lag-offense-design.md §3.1): one structure in every regime
    for r in ("risk_on", "neutral", "risk_off"):
        g = o["regimes"][r]
        assert g["tsmc"] == CFG["lag"]["tsmc"] and g["cash"] == [0.015, 0.03] and g["defensive_min"] == 0
        assert g["high_beta_cap"] == 0.45 and g["ai_min"] == 0.8 and g["turnover"] == 0.15
        assert g["stance"] == "aggressive" and g["beta"] is None
    assert o["theme_group_cap"]["risk_off"] == 0.20 and o["high_vol"]["cap"] == CFG["lag"]["high_vol_cap"]
    assert o["drawdown"]["stage1_dd"] > 1 and o["drawdown"]["stage2_dd"] > 1 and o["regime_change_turnover"] == 0.15
    assert o["structure"]["fill_leftover"] is True and o["last_days_open"] is True
    assert S["top10_min"] == 0.65 and S["regimes"]["risk_off"]["tsmc"] == [0.22, 0.24]   # the loaded strategy is untouched
    assert S["theme_group_cap"]["risk_off"] == 0.15 and "fill_leftover" not in S["structure"]


def test_lead_overlay():
    o = rank_overlay(S, "lead")
    assert o["structure"]["core_count"] == [11, 13] and o["structure"]["core_weight"] == [0.03, 0.08]
    assert o["top10_min"] == 0.58
    assert [round(x, 3) for x in o["regimes"]["risk_on"]["beta"]] == [1.075, 1.125]
    assert [round(x, 3) for x in o["regimes"]["risk_off"]["beta"]] == [0.9, 1.0]
    assert all(o["regimes"][r]["turnover"] == 0.08 for r in o["regimes"]) and o["event_day_turnover"] == 0.08
    assert o["regime_change_turnover"] == S["regime_change_turnover"]
    assert {o["regimes"][r]["stance"] for r in o["regimes"]} == {"neutral"}
    assert all(o["regimes"][r]["tsmc"] == S["regimes"][r]["tsmc"] for r in o["regimes"])
    assert "tail_fixed" not in o["structure"]


def test_near_and_off_leave_the_strategy_alone():
    assert rank_overlay(S, "near") == S and rank_overlay(S, "off") == S


def test_state_round_trips_through_the_journal():
    s = RankState("lag", 1.8, 1.0e9, 1.08e9, 0.012, 14, None, 0.066)
    assert RankState(**s.as_record()) == s
    old = {k: v for k, v in s.as_record().items() if k != "need"}         # a journal line from before 11/2
    assert RankState(**old).need is None


def _lag_world(tmp_path, monkeypatch):
    """Day 2 (10/28) with the rule switched on from 10/1 and a board where the 6th place is 10% ahead."""
    import agent.day as day_mod
    from tests.world_helpers import fixture_fetchers, run_day1, write_day2_pack
    on = dict(S) | {"rank_rule": dict(CFG) | {"start": date(2026, 10, 1)}}
    monkeypatch.setattr(day_mod, "load_strategy", lambda: copy.deepcopy(on))
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    sox = IntlQuote("^SOX", date(2026, 10, 27), 100.0, 100.0, 0.0)            # the morning's US close is in
    # 13 students, the median with us: the 6th 10% ahead, projected from day 1 to day 24, is z ≈ 14.6 > 1.5
    return (paths, fixture_fetchers(frame, taiex, intl={"^SOX": sox}),
            board(1.00e9, [1.12e9] * 5 + [1.10e9] + [1.00e9] * 6))


def test_a_lagging_day_builds_concentrated_baselines_that_still_pass_the_gate(tmp_path, monkeypatch):
    from agent.day import prepare_day, program_version
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    plain = prepare_day(date(2026, 10, 28), paths, fetchers, NOW)              # no board: the rule keeps the strategy
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    assert plain.rank.mode == "near" and day.rank.mode == "lag" and day.strategy["structure"]["core_count"] == [8, 9]
    v = program_version(day)
    assert v.status == "ok" and v.version == "program", v.issues
    # the ideal books (before the day's turnover cap and the 5-day minimum hold, which keep day 1's TSMC on day 2)
    from agent.features.baselines import _Builder
    b = _Builder(day.ctx, "neutral")
    ideal, roles = b.ideal()
    lag_tsmc = pytest.approx(sum(CFG["lag"]["tsmc"]) / 2, abs=0.005)        # 12-14% until 11/14, 5-6% after
    assert ideal["2330"] == lag_tsmc and _Builder(plain.ctx, "neutral").ideal()[0]["2330"] > 0.20
    assert _Builder(day.ctx, "risk_off").ideal()[0]["2330"] == lag_tsmc    # 11/3: risk_off too
    tails = {c: w for c, w in ideal.items() if roles[c] == "tail"}
    raised = {n.split()[0] for n in b.notes if " raised to " in n}            # what capped cores leave goes on down
    assert tails and all(w == pytest.approx(0.008) or c in raised for c, w in tails.items())

    def top10(w):
        return sum(sorted(w.values(), reverse=True)[:10])

    assert top10(day.baselines["neutral"].weights) > top10(plain.baselines["neutral"].weights)


def test_the_evening_records_the_rank_and_the_morning_reuses_it(tmp_path, monkeypatch):
    import agent.run_daily as rd
    from agent.journal import load_journal
    from tests.world_helpers import NOW, FakeFlowPortal
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28", ranking=lagging)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, NOW, portal=portal, llm=False)
    assert load_journal(paths.memory_dir)[-1]["rank"]["mode"] == "lag"
    seen = []
    real = rd.prepare_day
    monkeypatch.setattr(rd, "prepare_day", lambda *a, **k: seen.append(k.get("rank_mode")) or real(*a, **k))
    rd.run_final(date(2026, 10, 28), paths, fetchers, NOW, portal=portal, sleep_fn=lambda s: None, llm=True,
                 runner=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no claude in tests")))
    assert seen == ["lag"]                        # last night sent only the program version: the morning re-decides


def test_the_packet_tells_claude_the_rank_mode(tmp_path, monkeypatch):
    from agent.day import prepare_day
    from agent.prompt.build import build_packet, packet_extras
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    extras = packet_extras(day, mode="prelim", anchor_label="x", allowed_regimes=("neutral",), cash_range=(0.02, 0.05),
                           budget={"budget": 0.16, "per_name": 0.03, "tsmc_per_name": 0.02, "max_new": 3, "max_drop": 3})
    line = next(x for x in build_packet(day, extras).splitlines() if x.startswith("- 名次規則"))
    need = 0.10 * math.sqrt(24 / 1)                                 # the 6th's 10% lead projected from day 1
    z = need / (CFG["te_daily"] * math.sqrt(23))
    assert "明顯落後（進攻模式）" in line and "核心 8–9 檔" in line and f"z {z:+.2f}" in line
    lo, hi = CFG["lag"]["tsmc"]
    assert f"預估最後的第 6 名要再贏 {need:.1%}" in line and f"台積電 {lo:.0%}–{hi:.0%}" in line and "前 6 的機率" in line
    assert "不設 beta 目標" in line and "盤勢只影響排名" in line
    assert "偏空時不降" not in line and "偏空除外" not in line


def test_the_llm_version_takes_its_stance_from_the_rank_rule(tmp_path, monkeypatch):
    from agent.day import prepare_day, program_version
    from agent.llm_stage import run_llm_version
    from tests.llm_helpers import FakeRunner, decision_for, ok
    from tests.world_helpers import NOW
    from agent.features.rebuild import reserve
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    reserve(paths.memory_dir, date(2026, 10, 27), NOW, {"mode": "prelim"})   # an ordinary lag day: no LLM on a rebuild
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    assert day.rank.mode == "lag" and not day.ctx.rebuild
    out = run_llm_version(day, program_version(day), runner=FakeRunner([ok(decision_for(day, regime="neutral"))]))
    assert out.status == "ok", (out.error_kind, out.gate_log)
    assert out.version.doc["market_view"]["stance"] == "aggressive"          # neutral regime, lagging


def test_the_day_reads_the_kept_boards_for_its_tracking_error(tmp_path, monkeypatch):
    from agent.day import prepare_day
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    kept = paths.runs_dir / "ranking"
    kept.mkdir(parents=True, exist_ok=True)
    for i in range(12):
        d = date(2026, 10, 1) + timedelta(days=i)
        (kept / f"{d:%Y%m%d}-193000.json").write_text(
            json.dumps(real_board(0.9e9 * (1 + 0.003 * (-1) ** i), six_ahead(1.0e9), day=str(d))), encoding="utf-8")
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    assert day.rank.te != CFG["te_daily"] and day.rank.te > 0
