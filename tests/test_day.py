from datetime import date

from agent.day import gate_context, prepare_day, program_version, taiex_ret20
from agent.features.shortlist import thesis_bench
from agent.ingest.flows import InstFlow
from agent.journal import load_journal
from agent.risk.gate import run_gate
from tests.world_helpers import NOW, fixture_fetchers, make_world, run_day1, write_day2_pack, write_pack


def test_prepare_day_then_program_version_matches_run_prelim(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    day = prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW)
    v = program_version(day)
    assert v.status == "ok" and v.version == "program" and 21 <= len(v.target_shares) <= 24
    assert abs(sum(v.target_weights.values()) - 0.88) < 0.03            # 第一天投入約 88%


def test_journal_keeps_baseline_and_final_weights(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    rec = load_journal(paths.memory_dir)[-1]
    assert rec["version"] == "program" and rec["baseline_weights"] and rec["final_weights"]
    assert set(rec["final_weights"]) == set(rec["holdings"])


def _day2_one_thesis_broken(tmp_path):
    """Day 2 (10/28): every day-1 holding is one day old, and institutions sold the best-ranked one below its
    60-day line and lagging its comparison over 20 days on every day, so its thesis broke (design §6.4, the 11/11
    peer-relative test) while the others still hold."""
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    fetchers = fixture_fetchers(frame, taiex)
    probe = prepare_day(date(2026, 10, 28), paths, fetchers, NOW)
    ranks = probe.baselines[probe.regime.suggested].ranks
    bench = thesis_bench(probe.feats, probe.universe, taiex_ret20(probe.panel, probe.asof), probe.strategy["tsmc_code"])

    def lags(c):
        ref, _ = bench.of(c)
        return probe.feats[c].ret20 is not None and ref is not None and probe.feats[c].ret20 < ref

    broken = min((c for c in probe.dp.tradable_shares if probe.feats[c].above_ma60 is False and c in ranks and lags(c)),
                 key=ranks.get)
    flows = fetchers.flows

    def selling(day, store):
        got, snaps = flows(day, store)
        return got | {broken: InstFlow(broken, day, -1000, -1000)}, snaps

    fetchers.flows = selling
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW)
    assert all(f[broken].foreign_net_shares + f[broken].trust_net_shares < 0 for f in day.flows[-3:])
    return day, broken


def test_claude_may_cut_a_young_holding_only_when_its_thesis_broke(tmp_path):
    day, broken = _day2_one_thesis_broken(tmp_path)
    other = next(c for c in sorted(day.dp.tradable_shares) if c not in (broken, day.strategy["tsmc_code"]))
    target = dict(day.dp.tradable_shares) | {broken: 0, other: 0}
    ctx = gate_context(day, day.regime.suggested, None, day.baselines[day.regime.suggested].compliance)
    held_back = {e.path for e in run_gate(ctx, target) if e.code == "E_MIN_HOLD"}
    assert f"target/{broken}" not in held_back and f"target/{other}" in held_back


def test_the_program_version_sells_a_young_holding_whose_thesis_broke(tmp_path):
    day, broken = _day2_one_thesis_broken(tmp_path)
    v = program_version(day)
    assert v.status == "ok", v.issues
    assert v.target_shares.get(broken, 0) < day.dp.tradable_shares[broken]
