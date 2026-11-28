"""The lag mode as an offensive book (docs/superpowers/specs/2026-11-03-lag-offense-design.md)."""
import copy
import json
import math
from dataclasses import replace
from datetime import date

import pytest

from agent.features.baselines import _Builder
from tests.test_rank import _lag_world

REGIMES = ("risk_on", "neutral", "risk_off")


@pytest.fixture
def lag_day(tmp_path, monkeypatch):
    from agent.day import prepare_day
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    assert day.rank.mode == "lag"
    return day


def test_risk_off_lag_ideal_is_offensive(lag_day):
    b = _Builder(lag_day.ctx, "risk_off")
    ideal, roles = b.ideal()
    lo, hi = b.S["rank_rule"]["lag"]["tsmc"]
    assert lo - 1e-9 <= ideal["2330"] <= hi + 1e-9 and "defensive" not in roles.values()
    cores = [c for c, r in roles.items() if r == "core"]
    assert len(cores) >= 8 and all(ideal[c] >= 0.07 - 1e-9 for c in cores)
    assert not any("too small" in n for n in b.notes)
    assert 0.015 - 1e-9 <= 1 - sum(ideal.values()) <= 0.03 + 1e-9


def test_three_lag_baselines_share_the_structure(lag_day):
    books = {r: _Builder(lag_day.ctx, r).ideal() for r in REGIMES}
    assert len({round(w["2330"], 6) for w, _ in books.values()}) == 1
    assert all("defensive" not in roles.values() for _, roles in books.values())
    assert len({round(1 - sum(w.values()), 3) for w, _ in books.values()}) == 1


def test_drawdown_does_not_turn_a_lag_day_defensive(lag_day):
    b = _Builder(replace(lag_day.ctx, drawdown=0.13), "neutral")
    b.ideal()
    assert b.key == "neutral" and not any("cash raised" in n for n in b.notes)


def test_no_beta_adjustment_in_the_lag_mode(lag_day):
    b = _Builder(lag_day.ctx, "neutral")
    assert b.reg["beta"] is None
    w = {"2330": 0.13, "2454": 0.5}
    assert b._beta_adjust(dict(w), {"2330": "tsmc", "2454": "core"}) == w


def test_a_lag_core_drifted_over_10_percent_is_trimmed_outside_the_cap(lag_day):
    b = _Builder(lag_day.ctx, "neutral")
    c = next(c for c in b.w0 if c != "2330")
    b.w0[c] = 0.104
    final, compliance = b.trade(*b.ideal())
    assert final[c] <= 0.09 + 1e-9 and c in compliance


# ---- Task 2: the lag ideal spends its whole budget (spec §3.1) ----------------------------------------------------

LAG_CASH = 0.0225          # the middle of the lag cash range [0.015, 0.03]


def _with_vol(ctx, codes, vol):
    """Those names high-volatility, with the high-volatility cap at the core floor so they cannot grow (the 11/4
    scenario: 7% then; the lag cap is 9% from 11/14)."""
    s = copy.deepcopy(ctx.strategy)
    s["high_vol"]["cap"] = s["structure"]["core_weight"][0]
    return replace(ctx, strategy=s,
                   features={c: (replace(f, vol20=vol) if c in codes else f) for c, f in ctx.features.items()})


def _cores(ctx, regime="neutral"):
    ideal, roles = _Builder(ctx, regime).ideal()
    return [c for c, r in roles.items() if r == "core"], ideal, roles


def test_lag_weights_close(lag_day):
    for r in REGIMES:
        ideal, _ = _Builder(lag_day.ctx, r).ideal()
        assert abs(sum(ideal.values()) + LAG_CASH - 1) <= 0.005, r


def test_capped_cores_hand_the_rest_to_tsmc_then_the_next_name(lag_day):
    cores, _, _ = _cores(lag_day.ctx)
    ctx = _with_vol(lag_day.ctx, set(cores), 0.8)         # high-vol cap 7% = the core floor: the cores cannot take it all
    b = _Builder(ctx, "neutral")
    ideal, roles = b.ideal()
    assert ideal["2330"] == pytest.approx(b.reg["tsmc"][1], abs=1e-9)
    assert any(c not in cores and c != "2330" and w > 0.0081 for c, w in ideal.items())   # the next-ranked name joined
    assert abs(sum(ideal.values()) + LAG_CASH - 1) <= 0.005
    assert all(w <= 0.09 + 1e-9 for c, w in ideal.items() if c != "2330")
    from agent.features.baselines import GROUP_MARGIN
    assert all(u <= 0.20 - GROUP_MARGIN + 1e-9 for u in b._group_use(ideal).values())
    assert len([w for w in ideal.values() if w > 0]) <= 24


def test_leftover_that_no_name_can_take_stays_cash_with_a_reason(lag_day):
    cores, ideal0, roles0 = _cores(lag_day.ctx)
    ctx = _with_vol(lag_day.ctx, set(cores), 0.8)
    keep = set(ideal0)
    tails = {c for c, r in roles0.items() if r == "tail"}         # a score below zero: a tail, never a name to grow
    ctx = replace(ctx, exclude=frozenset(c for c in ctx.universe if c not in keep),
                  features={c: (replace(f, scores={k: -1.0 for k in f.scores}) if c in tails else f)
                            for c, f in ctx.features.items()})
    b = _Builder(ctx, "neutral")
    ideal, _ = b.ideal()
    assert 1 - sum(ideal.values()) > 0.03
    assert any("left in cash" in n for n in b.notes)
    assert ideal["2330"] == pytest.approx(b.reg["tsmc"][1], abs=1e-9)


def test_leftover_goes_to_the_eligible_tails_before_cash(lag_day):
    """11/4 real data: 41 of 90 AI names broken, the cores at their caps (high-vol 7%, a full group) and the one
    eligible name left out in a full group, while eligible tails in groups with room stayed at 0.8%: 4% (6.3% in all)
    sat in cash. The book's own eligible names grow first, best-ranked first, within every cap."""
    from agent.features.baselines import GROUP_MARGIN
    cores, ideal0, roles0 = _cores(lag_day.ctx)
    ctx = _with_vol(lag_day.ctx, set(cores), 0.8)
    ctx = replace(ctx, exclude=frozenset(c for c in ctx.universe if c not in set(ideal0)))
    b = _Builder(ctx, "neutral")
    ideal, roles = b.ideal()
    assert abs(sum(ideal.values()) + LAG_CASH - 1) <= 0.005, b.notes
    assert set(ideal) == set(ideal0)                              # no new name: the tails took it
    use = b._group_use(ideal0)
    tails = sorted((c for c, r in roles0.items() if r == "tail"), key=lambda c: b.ranks[c])
    first = next(c for c in tails if use[b.U[c].theme_group] < 0.20 - GROUP_MARGIN - 0.03)
    assert ideal[first] > 0.03 and any(n.startswith(f"{first} raised") for n in b.notes), b.notes
    assert all(roles[c] == ("core" if ideal[c] >= 0.07 - 1e-9 else "tail") for c in tails)
    assert ideal["2330"] == pytest.approx(b.reg["tsmc"][1], abs=1e-9)
    assert all(w <= 0.09 + 1e-9 for c, w in ideal.items() if c != "2330")
    assert all(ideal[c] <= b.S["high_vol"]["cap"] + 1e-9 for c in ideal
               if c != "2330" and (ctx.features[c].vol20 or 0) > b.S["high_vol"]["vol20"])
    assert all(u <= 0.20 - GROUP_MARGIN + 1e-9 for u in b._group_use(ideal).values())
    assert sum(w for c, w in ideal.items() if c != "2330" and b._hb(c)) <= b.reg["high_beta_cap"] - GROUP_MARGIN + 1e-9


def test_the_cash_floor_keeps_the_rounding_margin_after_fees_and_taxes(lag_day):
    """11/4 real data: the rebuild's cash after costs 8.22%, under the gate's 8.3% floor. The 0.3% margin is for lot
    rounding; the fees and taxes (about 0.25% at 85% turnover) had come out of it."""
    from agent.features.baselines import CASH_MARGIN
    b = _Builder(lag_day.ctx, "neutral")
    cb, R = b.S["cash_buffer"], lag_day.ctx.rules
    final = dict(b.w0)
    sold = [c for c in sorted(b.w0, key=lambda c: -b.w0[c]) if c != "2330"][:6]
    for c in sold:
        final[c] = 0.0
    s = sum(b.w0[c] for c in sold)
    new = [c for c in b.ranked if c not in b.w0][:5]
    buy = (1 - sum(b.w0.values()) + (1 - cb["floor_trade_mult"]) * s - CASH_MARGIN - 1e-4) / (1 + cb["floor_trade_mult"])
    require = cb["floor_trade_mult"] * (s + buy) > cb["floor_min"] and buy > 0
    assert require, "the turnover floor binds"
    final |= {c: buy / len(new) for c in new}
    out = b._cash_floor(dict(final), set())
    gross = sum(abs(out.get(c, 0.0) - b.w0.get(c, 0.0)) for c in set(out) | set(b.w0))
    sells = sum(max(0.0, b.w0[c] - out.get(c, 0.0)) for c in b.w0)
    cost = R["fee_rate"] * gross + R["sell_tax_rate"] * sells
    cash = (1 - sum(out.values()) - cost) / (1 - cost)                  # as the gate's simulation counts it
    assert cash >= max(cb["floor_min"], cb["floor_trade_mult"] * gross) + CASH_MARGIN - 1e-9, (cash, gross, cost)


# ---- whole lots against the gate's cash floor and turnover cap (11/4 acceptance, the days after the rebuild) -------

def _dear(ctx, n):
    """`n` names not held made dear: one lot is 0.5% of the test book, as one lot of 3443 is 0.75% of ours."""
    b = _Builder(ctx, "neutral")
    names = [c for c in b.ranked if c not in b.w0][:n]
    return replace(ctx, prev_close=ctx.prev_close | dict.fromkeys(names, 5000.0), rebuild=False), names


def _cheap(b, n, skip):
    return sorted((c for c in b.ranked if c not in b.w0 and c not in skip), key=lambda c: (b.px[c], c))[:n]


def _gate_numbers(b, shares):
    """The cash after costs, the cash floor and the turnover, as the gate counts them."""
    from agent.risk.simulate import derive_orders, simulate
    orders = derive_orders(shares, b.current)
    sim = simulate(b.ctx.dp.account.cash, b.current, b.value, orders, b.ctx.rules["fee_rate"], b.ctx.rules["sell_tax_rate"])
    cb = b.S["cash_buffer"]
    return (sim.cash_ratio_after, max(cb["floor_min"], cb["floor_trade_mult"] * sim.gross_trade_ratio),
            sum(o.shares * b.value[o.ticker] for o in orders) / b.nav)


def test_whole_lots_that_take_the_cash_under_the_gate_floor_come_off_the_buy_rounded_up(lag_day):
    """The day after the 11/4 rebuild: the weights kept the floor, the whole lots (3443 sold one lot short of its
    1.02%) left 1.38% against the gate's 1.5%, and the risk_off version gave way to neutral, whose cores differ."""
    ctx, (big,) = _dear(lag_day.ctx, 1)
    b = _Builder(ctx, "neutral")
    fee, floor_min = b.ctx.rules["fee_rate"], b.S["cash_buffer"]["floor_min"]
    lot = b.px[big] * 1000 / b.nav
    fill = _cheap(b, 3, {big})
    final = dict(b.w0) | {big: 2.51 * lot}                   # rounds up to 3 lots: half a lot over its weight
    rest = (1 - sum(b.w0.values()) - floor_min - 0.25 * lot) / (1 + fee) - final[big]
    final |= {c: rest / len(fill) for c in fill}             # the weights' cash a quarter lot over the floor
    shares = b.lots(final, set())
    cash, floor, _ = _gate_numbers(b, shares)
    assert shares[big] == 3000 and cash < floor, (cash, floor)
    fitted = b._fit_lots(dict(shares), final, set())
    cash, floor, _ = _gate_numbers(b, fitted)
    assert cash >= floor and fitted == shares | {big: 2000}, (cash, floor, fitted)
    assert any(n.startswith("whole lots") and big in n for n in b.notes), b.notes


def test_whole_lots_that_take_the_turnover_over_its_cap_come_off_the_buys_rounded_up(lag_day):
    """Two days after the 11/4 rebuild: the weights scaled to the 15% cap, the whole lots traded 15.23%, over the
    gate's 0.2% tolerance."""
    from agent.features.baselines import turnover_cap
    ctx, dear = _dear(lag_day.ctx, 3)
    b = _Builder(ctx, "neutral")
    cap = turnover_cap(b.S, b.key, ctx.trade_date, ctx.regime_changed, False, False)
    final = dict(b.w0) | {c: 2.51 * b.px[c] * 1000 / b.nav for c in dear}
    sold = [c for c in sorted(b.w0, key=lambda c: (-b.w0[c], c)) if c != "2330"][:1]
    final |= dict.fromkeys(sold, 0.0)
    fill = _cheap(b, 4, set(dear))
    rest = cap - sum(b.w0[c] for c in sold) - sum(final[c] for c in dear)
    final |= {c: rest / len(fill) for c in fill}             # the weights trade the cap exactly
    shares = b.lots(final, set())
    cash, floor, turnover = _gate_numbers(b, shares)
    assert rest > 0 and turnover > cap + 0.002 and cash > floor, (rest, turnover, cash)
    fitted = b._fit_lots(dict(shares), final, set())
    cash, floor, turnover = _gate_numbers(b, fitted)
    assert turnover <= cap + 0.002 and cash >= floor, (turnover, cash, floor)
    assert all(fitted.get(c, 0) == n for c, n in shares.items() if c not in dear) and all(fitted[c] >= 2000 for c in dear), (
        {c: (shares[c], fitted[c]) for c in dear}, b.notes)


def test_near_mode_never_fills_the_leftover(tmp_path, monkeypatch):
    from agent.day import prepare_day
    from tests.world_helpers import NOW
    paths, fetchers, _ = _lag_world(tmp_path, monkeypatch)
    plain = prepare_day(date(2026, 10, 28), paths, fetchers, NOW)
    monkeypatch.setattr(_Builder, "_fill_leftover", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")),
                        raising=False)
    for r in REGIMES:
        _Builder(plain.ctx, r).ideal()


# ---- Task 4: one turnover cap, and the lag mode trades on 11/25–26 (spec §3.2, §3.5) ------------------------------

def test_turnover_cap_order():
    import copy

    from agent.config import load_strategy
    from agent.features.baselines import turnover_cap
    from agent.features.rank import rank_overlay
    S = load_strategy()
    lag = rank_overlay(S, "lag")
    event = date.fromisoformat(str(S["event_days"][0]))
    plain = date(2026, 11, 4)
    assert turnover_cap(lag, "neutral", event, True, rebuild=True, frozen=False) == math.inf   # 11/3: no fixed cap
    assert turnover_cap(lag, "risk_off", plain, True, rebuild=False, frozen=False) == 0.15
    assert turnover_cap(lag, "risk_off", plain, False, rebuild=False, frozen=True) == 0.0
    assert turnover_cap(S, "neutral", plain, False, rebuild=False, frozen=False) == S["regimes"]["neutral"]["turnover"]
    assert turnover_cap(S, "neutral", plain, True, rebuild=False, frozen=False) == S["regime_change_turnover"]
    assert turnover_cap(S, "neutral", event, False, rebuild=False, frozen=False) == S["event_day_turnover"]
    s2 = copy.deepcopy(S)
    s2["event_days"] = [str(d) for d in S["event_days"]]          # strings or dates, the same day
    assert turnover_cap(s2, "neutral", event, False, rebuild=False, frozen=False) == S["event_day_turnover"]


def test_last_days_open_in_the_lag_mode_except_the_final_day():
    from agent.config import load_rules, load_strategy
    from agent.features.baselines import last_days
    from agent.features.rank import rank_overlay
    S, R = load_strategy(), load_rules()
    d25, d26, d27 = (date.fromisoformat(str(d)) for d in R["trading_days"][-3:])
    lag = rank_overlay(S, "lag")
    assert [last_days(d, R, lag) for d in (d25, d26, d27)] == [False, False, True]
    assert [last_days(d, R, S) for d in (d25, d26, d27)] == [True, True, True]


def _lag_evening(tmp_path, monkeypatch):
    import agent.run_daily as rd
    from tests.world_helpers import NOW, FakeFlowPortal
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28", ranking=lagging)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, NOW, portal=portal, llm=False)
    return rd, paths, fetchers, portal


def test_the_morning_of_nov_25_runs_in_the_lag_mode(tmp_path, monkeypatch, quiet_notifications):
    from agent.config import load_rules
    from tests.world_helpers import NOW
    rd, paths, fetchers, portal = _lag_evening(tmp_path, monkeypatch)
    rules = load_rules() | {"trading_days": ["2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30"]}
    monkeypatch.setattr(rd, "load_rules", lambda: rules)          # 10/28 is now the third trading day from the end
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, NOW, portal=portal, sleep_fn=lambda s: None, llm=False)
    assert not any("只做合規性交易" in n for n in out.notes), out.notes
    rules["trading_days"] = ["2026-10-27", "2026-10-28"]           # the final day: frozen in every mode
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, NOW, portal=portal, sleep_fn=lambda s: None, llm=False)
    assert any("只做合規性交易" in n for n in out.notes)


def test_gate_and_merge_use_the_same_cap(lag_day, monkeypatch):
    import agent.llm_stage as ls
    import agent.risk.gate as gate
    from agent.day import gate_context, program_version
    from tests.llm_helpers import FakeRunner, decision_for, ok
    seen = []

    def cap(*a, **k):
        seen.append((a, k))
        return 0.0123

    monkeypatch.setattr(gate, "turnover_cap", cap)
    monkeypatch.setattr(ls, "turnover_cap", cap)
    b = lag_day.baselines["neutral"]
    errs = gate.run_gate(gate_context(lag_day, "neutral", None, b.compliance), b.target_shares)
    assert any(e.code == "E_TURNOVER" and "1%" in e.expected for e in errs)
    got = {}
    monkeypatch.setattr(ls, "merge_decision", lambda *a, **k: got.setdefault("cap", a[5]) and (_ for _ in ()).throw(
        RuntimeError("stop")))
    v = program_version(lag_day)
    out = ls.run_llm_version(lag_day, v, runner=FakeRunner([ok(decision_for(lag_day))] * 3))   # the stage swallows it
    assert out.status != "ok" and got["cap"] == 0.0123 and len(seen) >= 2


# ---- Task 6: the rebuild day moves all the way, within 80% (spec §3.2) --------------------------------------------

def _rebuilding(ctx, **kw):
    return replace(ctx, rebuild=True, **kw)


def test_the_rebuild_day_moves_all_the_way(lag_day):
    b = _Builder(_rebuilding(lag_day.ctx), "neutral")
    ideal, roles = b.ideal()
    final = b._rebalance(ideal, roles)
    assert any("rebuild: turnover" in n for n in b.notes)
    assert not any("scaled" in n for n in b.notes), b.notes
    for c, w in ideal.items():
        if c not in b.frozen:     # partial_move 1.0, no rank filter on buys, no no-trade band (review A)
            assert final[c] == pytest.approx(w, abs=1e-9), c
    for c in b.w0:                     # held but not wanted: sold whatever its rank, unless a tail keeps the 24
        if c not in ideal and c not in b.frozen and c in b.U:
            kept = any(n.startswith(f"{c} kept as a tail name to keep 24") for n in b.notes)
            assert final[c] == (b.tail if kept else 0.0), (c, b.notes)
    assert final["2330"] < b.w0["2330"] - 0.05                        # day 1's TSMC, still inside 5 days, is cut


def test_the_day_after_the_rebuild_is_ordinary(lag_day):
    b = _Builder(replace(lag_day.ctx, rebuild=False), "neutral")
    final = b._rebalance(*b.ideal())
    total = sum(abs(final.get(c, 0.0) - b.w0.get(c, 0.0)) for c in set(final) | set(b.w0))
    assert total <= 0.15 + 1e-6
    young = [c for c in b.w0 if lag_day.ctx.holding_days.get(c, 99) < 5 and c not in lag_day.ctx.thesis_broken]
    assert young and all(final.get(c, 0.0) >= b.w0[c] - 1e-9 for c in young),         [(c, b.w0[c], final.get(c)) for c in young if final.get(c, 0.0) < b.w0[c] - 1e-9]


def test_a_rebuild_over_80_percent_is_scaled_and_says_so(lag_day):
    import copy
    s = copy.deepcopy(lag_day.ctx.strategy)
    s["rank_rule"]["lag"]["rebuild"]["turnover"] = 0.30
    b = _Builder(_rebuilding(lag_day.ctx, strategy=s), "neutral")
    final = b._rebalance(*b.ideal())
    total = sum(abs(final.get(c, 0.0) - b.w0.get(c, 0.0)) for c in set(final) | set(b.w0))
    assert total <= 0.30 + 1e-6
    assert any(n.startswith("rebuild scaled to 30%") and "left for later days" in n for n in b.notes)


def test_gate_accepts_the_rebuild_only_on_the_rebuild_day(lag_day):
    from agent.day import gate_context
    from agent.features.baselines import build_baseline
    from agent.risk.gate import run_gate
    day = replace(lag_day, ctx=_rebuilding(lag_day.ctx))
    b = build_baseline(day.ctx, "neutral")
    g = gate_context(day, "neutral", None, b.compliance)
    assert g.rebuild is True
    codes = {e.code for e in run_gate(g, b.target_shares)}
    assert not codes & {"E_TURNOVER", "E_MIN_HOLD"}, codes
    codes = {e.code for e in run_gate(replace(g, rebuild=False), b.target_shares)}
    assert "E_TURNOVER" in codes


def test_a_halted_holding_stays_through_the_rebuild(lag_day):
    from agent.day import gate_context
    from agent.features.baselines import build_baseline
    from agent.risk.gate import run_gate
    held = next(c for c in lag_day.dp.tradable_shares if c != "2330")
    day = replace(lag_day, ctx=_rebuilding(lag_day.ctx, halted=frozenset({held})))
    b = build_baseline(day.ctx, "neutral")
    assert b.target_shares[held] == lag_day.dp.tradable_shares[held]
    assert 20 <= sum(1 for n in b.target_shares.values() if n > 0) <= 30
    assert run_gate(gate_context(day, "neutral", None, b.compliance), b.target_shares) == []


def test_prepare_day_turns_the_rebuild_on_once(tmp_path, monkeypatch):
    from agent.day import prepare_day
    from agent.features.rebuild import reserve
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    assert prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging).ctx.rebuild is True
    reserve(paths.memory_dir, date(2026, 10, 27), NOW, {"mode": "prelim"})      # settled: executed or unknown
    assert prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging).ctx.rebuild is False


def test_journal_records_the_rebuild_flag(lag_day):
    from agent.day import program_version
    from agent.run_daily import journal_record
    assert lag_day.ctx.rebuild is True
    v = program_version(lag_day)
    assert v.status == "ok" and journal_record(lag_day, v)["lag_rebuild"] is True


# ---- Task 7: reserve before sending, fall back without the rebuild, notify (spec §3.2) ----------------------------

def _evening(tmp_path, monkeypatch, portal_cls=None, ranked=True):
    import agent.run_daily as rd
    from tests.world_helpers import NOW, FakeFlowPortal
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    portal = (portal_cls or FakeFlowPortal)(window_open=True, trading_day="2026-10-28",
                                            ranking=lagging if ranked else None)
    portal.memory_dir = paths.memory_dir
    return rd, paths, fetchers, portal, NOW


def _reserved_days(paths):
    return _reserved_in(paths.memory_dir)


def _reserved_in(memory_dir):
    from agent.features.rebuild import load_rebuild_log
    return [r["trade_date"] for r in load_rebuild_log(memory_dir) if r["kind"] == "reserve"]


def test_the_reservation_is_written_before_the_submit(tmp_path, monkeypatch, quiet_notifications):
    from tests.world_helpers import FakeFlowPortal

    class Seeing(FakeFlowPortal):
        seen: list = []

        def submit(self, path, trade_date, shots_dir):
            self.seen.append(_reserved_in(self.memory_dir))
            return super().submit(path, trade_date, shots_dir)

    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch, Seeing)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    assert portal.seen and all("2026-10-28" in s for s in portal.seen)


def test_a_crash_after_the_submit_still_counts_the_rebuild(tmp_path, monkeypatch, quiet_notifications):
    from agent.features.rebuild import load_rebuild_log, rebuild_state
    from agent.journal import load_journal
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch)
    monkeypatch.setattr(rd, "append_journal", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("power cut")))
    with pytest.raises(RuntimeError):
        rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    assert portal.submitted and _reserved_days(paths) == ["2026-10-28"]
    assert not any(r.get("trade_date") == "2026-10-28" for r in load_journal(paths.memory_dir))
    log = load_rebuild_log(paths.memory_dir)
    assert rebuild_state(log, date(2026, 10, 29), date(2026, 10, 28), "unknown", None) == "used"
    assert rebuild_state(log, date(2026, 10, 29), date(2026, 10, 28), "executed", None) == "used"


def _failing_gate(monkeypatch, when):
    import agent.day as day_mod
    from agent.risk.gate import GateError
    real = day_mod.run_gate
    monkeypatch.setattr(day_mod, "run_gate", lambda ctx, target: [GateError("E_TEST", "x", 1, "0", "test")]
                        if when(ctx) else real(ctx, target))


def test_a_rebuild_that_fails_the_gate_falls_back_to_an_ordinary_lag_version(tmp_path, monkeypatch, quiet_notifications):
    from agent.journal import load_journal
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch)
    _failing_gate(monkeypatch, lambda ctx: ctx.rebuild)
    out = rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    rec = load_journal(paths.memory_dir)[-1]
    assert out.status == "ok" and rec["version"] == "program" and rec["lag_rebuild"] is False
    assert any("重建版本沒通過閘門" in n for n in rec["notes"]) and _reserved_days(paths) == []


def test_an_ordinary_fallback_that_also_fails_ends_in_the_hold_version(tmp_path, monkeypatch, quiet_notifications):
    from agent.journal import load_journal
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch)
    _failing_gate(monkeypatch, lambda ctx: True)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    rec = load_journal(paths.memory_dir)[-1]
    assert rec["version"] == "hold" and rec["lag_rebuild"] is False and _reserved_days(paths) == []


def test_the_rebuild_notice_reports_turnover_and_cost(tmp_path, monkeypatch, quiet_notifications):
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    [(level, _, msg)] = [n for n in quiet_notifications if n[1] == "落後模式重建"]
    assert level == "info" and "換手" in msg and "成本" in msg and "%" in msg and "元" in msg


def test_a_non_lag_day_never_reserves(tmp_path, monkeypatch, quiet_notifications):
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch, ranked=False)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    assert _reserved_days(paths) == [] and not any(n[1] == "落後模式重建" for n in quiet_notifications)


# ---- Task 8: the packet states the lag goal; a crash week only raises a review (spec §3.6, §3.7) -------------------

def _packet(day):
    from agent.prompt.build import build_packet, packet_extras
    extras = packet_extras(day, mode="prelim", anchor_label="x", allowed_regimes=("neutral",), cash_range=(0.015, 0.03),
                           budget={"budget": 0.16, "per_name": 0.03, "tsmc_per_name": 0.02, "max_new": 3, "max_drop": 3})
    return build_packet(day, extras)


def test_the_rebuild_line_appears_only_on_the_rebuild_day(lag_day):
    assert "- 今天是落後模式的一次性重建：不設換手上限，只做移到目標所需的交易" in _packet(lag_day)
    assert "一次性重建" not in _packet(replace(lag_day, ctx=replace(lag_day.ctx, rebuild=False)))


def _crash_world(tmp_path, monkeypatch, drop):
    """The lag world with the TAIEX down `drop` over the last five rows of the market panel."""
    import pandas as pd

    from agent.day import _read_panel, prepare_day
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    f = paths.history_dir / "market_panel.csv"
    panel = _read_panel(f)
    base = panel["TAIEX"].iloc[-6]
    for i, k in enumerate(range(-5, 0), start=1):
        panel.iloc[k, panel.columns.get_loc("TAIEX")] = base * (1 + drop * i / 5)
    panel.index = pd.Index([str(d) for d in panel.index], name="date")
    panel.to_csv(f)
    return prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)


def test_a_crash_week_raises_one_alert_and_a_packet_line_but_keeps_the_structure(tmp_path, monkeypatch):
    day = _crash_world(tmp_path, monkeypatch, -0.09)
    assert day.crash_5d == pytest.approx(-0.09, abs=0.002)
    assert [a for a in day.alerts if a[0].startswith("大盤一週跌")] and \
        len([a for a in day.alerts if a[0].startswith("大盤一週跌")]) == 1
    assert "- 大盤 5 日 -9.0%：請逐一檢查核心股的論點是否失效" in _packet(day)
    for r in ("neutral", "risk_off"):
        ideal, _ = _Builder(day.ctx, r).ideal()
        assert abs(1 - sum(ideal.values()) - 0.0225) <= 0.005


def test_no_crash_line_above_minus_8_percent(tmp_path, monkeypatch):
    day = _crash_world(tmp_path, monkeypatch, -0.07)
    assert day.crash_5d is None and "大盤 5 日" not in _packet(day)


def test_a_risk_off_lag_rebuild_day_sends_a_clean_program_version(lag_day):
    """Self-review: risk_off with the aggressive lag stance had never gone through the whole program version."""
    from agent.day import program_version
    day = replace(lag_day, regime=replace(lag_day.regime, suggested="risk_off"))
    assert day.ctx.rebuild is True
    v = program_version(day)
    assert v.status == "ok" and v.version == "program" and v.regime_used == "risk_off" and v.issues == [], v.issues


# ---- 11/3 preview fixes: the rebuild has no fixed cap, and Claude sits the rebuild day out ----------------------

def test_the_rebuild_day_is_never_scaled_by_a_fixed_cap(lag_day):
    """The 11/3 real-data preview needed 110%: scaled to 80%, every old holding was only part-sold, the holdings
    maximum blocked the new names and cash rose to 15%. The rebuild now trades exactly the move to the ideal."""
    b = _Builder(lag_day.ctx, "neutral")
    assert lag_day.ctx.rebuild is True and lag_day.ctx.strategy["rank_rule"]["lag"]["rebuild"]["turnover"] is None
    final = b._rebalance(*b.ideal())
    assert not any("scaled" in n for n in b.notes)
    need = next(n for n in b.notes if n.startswith("rebuild: turnover"))
    total = sum(abs(final.get(c, 0.0) - b.w0.get(c, 0.0)) for c in set(final) | set(b.w0))
    assert need == f"rebuild: turnover {total:.1%} needed"


def test_no_llm_on_the_rebuild_day(tmp_path, monkeypatch, quiet_notifications):
    from agent.journal import load_journal
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch)
    called = []
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=True,
                  runner=lambda *a, **k: called.append(1) or (_ for _ in ()).throw(RuntimeError("no claude today")))
    rec = load_journal(paths.memory_dir)[-1]
    assert called == [] and rec["version"] == "program" and rec["lag_rebuild"] is True and "llm" not in rec


def test_the_rebuild_morning_keeps_the_evening_version(tmp_path, monkeypatch, quiet_notifications):
    from agent.morning import Trigger
    from tests.world_helpers import NOW
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    sent = len(portal.submitted)
    monkeypatch.setattr(rd, "morning_triggers", lambda *a, **k: [Trigger("sox", "費半 -5.0%")])
    called = []
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, NOW, portal=portal, sleep_fn=lambda s: None, llm=True,
                       runner=lambda *a, **k: called.append(1) or (_ for _ in ()).throw(RuntimeError("no claude")))
    assert called == [] and len(portal.submitted) == sent and any("重建日不跑 LLM" in n for n in out.notes)
    assert _reserved_days(paths) == ["2026-10-28"]               # the same reservation, nothing new taken


def test_a_group_filled_to_its_margin_is_not_frozen_by_rounding_noise(lag_day):
    b = _Builder(lag_day.ctx, "neutral")
    group = b.U["3131"].theme_group
    names = [c for c in b.U if b.U[c].theme_group == group and c in b.F][:3]
    room = b._group_cap() - 0.005                    # GROUP_MARGIN: the ideal squeezes a group to exactly this
    final = {c: room / 3 + (1e-12 if i == 0 else 0.0) for i, c in enumerate(names)}
    b.w0 = {c: 0.0 for c in names}
    out = b._respect_buckets(dict(final), {})
    assert out == final


def test_fill_spends_exactly_the_budget_when_both_bounds_bind():
    from agent.features.baselines import _fill
    raw = {"a": 10.0, "b": 1.0, "c": 1.0, "d": 1.0}
    w = _fill(raw, 0.295, 0.07, {c: 0.09 for c in raw})
    assert sum(w.values()) == pytest.approx(0.295, abs=1e-9)
    assert w["a"] == pytest.approx(0.085, abs=1e-9) and all(w[c] == pytest.approx(0.07) for c in "bcd")


def test_fill_keeps_the_proportional_answer_when_it_closes():
    from agent.features.baselines import _fill
    raw = {"a": 10.0, "b": 1.0, "c": 1.0, "d": 1.0}
    assert _fill(raw, 0.30, 0.07, {c: 0.09 for c in raw}) == pytest.approx({"a": 0.09, "b": 0.07, "c": 0.07, "d": 0.07})


def test_a_rebuild_too_big_for_the_cash_band_sends_whole_names_and_says_what_is_left(tmp_path, monkeypatch):
    from agent.day import program_version
    from agent.run_daily import _rebuild_notice
    from tests.test_review_lag_offense import _book_world
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 5)          # needs 133%: the band holds ~116%
    v = program_version(day)
    notes = day.baselines[v.regime_used].notes
    assert v.version == "program" and v.status == "ok"
    assert any(n.startswith("rebuild scaled to fit the gate's cash band") and "left for later days" in n for n in notes)
    assert 21 <= sum(1 for n in v.target_shares.values() if n > 0) <= 24
    assert "現金帶" in _rebuild_notice(day, v)


def test_no_rebuild_on_a_day_the_active_etf_holdings_are_missing(tmp_path, monkeypatch):
    from agent.day import prepare_day
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    (paths.inbox_dir / "active_etf_top15.csv").unlink()
    fetchers = replace(fetchers, etf=lambda *a, **k: [])
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    assert day.rank.mode == "lag" and day.ctx.fail_closed
    assert not day.ctx.rebuild                       # a big bet on a day the data is missing is an anti-goal (§2)


def test_a_failed_rebuild_keeps_its_gate_log_and_baselines_and_says_so(tmp_path, monkeypatch, quiet_notifications):
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch)
    _failing_gate(monkeypatch, lambda ctx: ctx.rebuild)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    run = paths.runs_dir / "2026-10-28" / "prelim"
    assert "E_TEST" in (run / "gate_rebuild.json").read_text(encoding="utf-8")
    assert "E_TEST" not in (run / "gate.json").read_text(encoding="utf-8")
    rebuilt = json.loads((run / "baselines_rebuild.json").read_text(encoding="utf-8"))
    ordinary = json.loads((run / "baselines.json").read_text(encoding="utf-8"))
    assert any(n.startswith("rebuild:") for n in rebuilt["neutral"]["notes"])
    assert not any(n.startswith("rebuild:") for n in ordinary["neutral"]["notes"])
    [(level, _, msg)] = [n for n in quiet_notifications if n[1] == "落後模式重建沒有做"]
    assert level == "warning" and "E_TEST" in msg


def test_a_shrunk_rebuild_buys_the_best_ranked_new_names_and_sells_the_worst_ranked_exits(tmp_path, monkeypatch):
    from tests.test_review_lag_offense import _book_world
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 0)           # needs 163%: about 80% fits
    b = _Builder(day.ctx, "neutral")
    ideal, roles = b.ideal()
    final, _ = b.trade(ideal, roles)
    assert any(n.startswith("rebuild scaled to fit") for n in b.notes), b.notes
    rank = lambda c: b.ranks.get(c, 10 ** 6)
    new = [c for c in ideal if b.w0.get(c, 0.0) <= 1e-9]
    bought, skipped = [c for c in new if final.get(c, 0.0) > 1e-9], [c for c in new if final.get(c, 0.0) <= 1e-9]
    # whole names, best first; a name whose group has no room is passed over, and the count may add later ones,
    # so the best-ranked new name is bought (the code-ordered sort had left rank 1 out), not a strict prefix
    assert bought and skipped and min(map(rank, bought)) < min(map(rank, skipped))
    broken = [c for c in b.w0 if c in b.ctx.thesis_broken and c not in b.frozen]
    assert broken and all(final.get(c, 0.0) <= 1e-9 for c in broken)        # sold whatever their rank (review 2 N4)
    exits = [c for c in b.w0 if c not in ideal and c in b.U and c not in b.frozen and c not in broken]
    # an exit whose group would break its cap if it stayed goes first (review 3 P1); the others go worst first
    group = lambda c: b.U[c].theme_group
    stay = lambda g: (sum(w for c, w in ideal.items() if c != "2330" and c in b.U and group(c) == g)
                      + sum(b.w0[c] for c in exits if group(c) == g))
    calm = [c for c in exits if stay(group(c)) <= b._group_cap() - 0.005 + 1e-9]
    sold, kept = [c for c in calm if final.get(c, 0.0) <= 1e-9], [c for c in calm if final.get(c, 0.0) > 1e-9]
    assert sold and kept and min(map(rank, sold)) > max(map(rank, kept))


def _unfilled_next_day(tmp_path, monkeypatch, unfilled):
    """The rebuild version filled except its `unfilled` least liquid new buys (a code with no VWAP is excluded, its
    sells still go through), then the next lag day built from that book."""
    from agent.day import prepare_day, program_version
    from agent.features.rebuild import reserve
    from agent.risk.simulate import derive_orders, simulate
    from tests.test_review_lag_offense import _book_world, _write_book
    from tests.world_helpers import NOW
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 10)
    v = program_version(day)
    dp = day.dp
    px = {c: 0.0 for c in dp.tradable_shares} | dp.prices_from_pack | day.prev_close
    new = sorted((c for c, n in v.target_shares.items() if n > 0 and c not in dp.tradable_shares),
                 key=lambda c: -day.feats[c].adv20)[-unfilled:]
    orders = [o for o in derive_orders(v.target_shares, dp.tradable_shares) if o.ticker not in new]
    sim = simulate(dp.account.cash, dp.tradable_shares, px, orders, day.rules["fee_rate"], day.rules["sell_tax_rate"])
    _write_book(tmp_path, {c: (n, px[c]) for c, n in sim.shares_after.items() if n > 0}, sim.cash_after)
    reserve(paths.memory_dir, date(2026, 10, 27), NOW, {"mode": "prelim"})
    return prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)


@pytest.mark.parametrize("unfilled", [2, 4, 99])
def test_new_buys_left_unfilled_after_a_rebuild_are_topped_back_up_the_next_day(tmp_path, monkeypatch, unfilled):
    """Sells filled, buys not: the day after, the program version is back to 21–24 holdings and clean at the gate
    (ChatGPT 11/3: the asymmetric fill; with all eleven new buys missing the turnover cap used to keep it at 11)."""
    from agent.day import gate_context, program_version
    from agent.risk.gate import run_gate
    day2 = _unfilled_next_day(tmp_path, monkeypatch, unfilled)
    v2 = program_version(day2)
    assert not day2.ctx.rebuild and v2.version == "program" and v2.status == "ok", (v2.version, v2.issues)
    assert 21 <= sum(1 for n in v2.target_shares.values() if n > 0) <= 24
    b2 = day2.baselines[v2.regime_used]
    assert run_gate(gate_context(day2, v2.regime_used, None, b2.compliance), v2.target_shares) == []


def test_the_hold_version_restores_the_count_too(tmp_path, monkeypatch):
    from agent.day import program_version
    day2 = _unfilled_next_day(tmp_path, monkeypatch, 99)
    _failing_gate(monkeypatch, lambda ctx: True)
    v2 = program_version(day2)
    assert v2.version == "hold" and v2.status == "ok", v2.issues
    assert sum(1 for n in v2.target_shares.values() if n > 0) >= 21


def test_a_rebuild_not_shrunk_keeps_its_settlement_notes(tmp_path, monkeypatch):
    from tests.test_review_lag_offense import _book_world
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 5)
    monkeypatch.setattr(_Builder, "_fits_cash_band", lambda self, final: False)    # no share of the move fits
    b = _Builder(day.ctx, "neutral")
    b.trade(*b.ideal())
    assert any(n.endswith("not shrunk") for n in b.notes)
    assert any(n.startswith("buys scaled by") for n in b.notes), b.notes          # review 2 N5: kept, not reset


def test_a_shrunk_rebuild_keeps_one_holding_over_the_gate_floor(tmp_path, monkeypatch):
    from tests.test_review_lag_offense import _book_world
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 0)
    b = _Builder(day.ctx, "neutral")
    final, _ = b.trade(*b.ideal())
    assert any(n.startswith("rebuild scaled to fit") for n in b.notes)
    assert 22 <= sum(1 for w in final.values() if w > 1e-9) <= 24        # two unfilled buys still leave 20 (review 3)


def test_a_day_without_the_active_etf_data_fills_the_count_only_below_the_contest_minimum(tmp_path, monkeypatch):
    day2 = _unfilled_next_day(tmp_path, monkeypatch, 4)          # 24 less 4: 20 holdings, legal, under our own 21
    assert sum(1 for n in day2.dp.tradable_shares.values() if n > 0) == 20
    b = _Builder(replace(day2.ctx, fail_closed=True), "neutral")
    _, compliance = b.trade(*b.ideal())
    assert not [c for c in compliance if c not in b.w0]                    # no new names on a day the data is missing


def test_a_name_whose_thesis_would_break_on_holding_it_is_not_bought(tmp_path, monkeypatch):
    """The SUE and the 60-day-line-with-selling tests need no entry price: a name failing them is not bought, held or
    not, or the day after buying it the program sells it, and the day after selling it buys it back (11/4 real-data
    acceptance: cash 8.8% → 18.9% in three days)."""
    import agent.features.shortlist as sl
    from agent.day import prepare_day, unbuyable
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    b = _Builder(day.ctx, "neutral")
    ideal, _ = b.ideal()
    x = next(c for c in b.ranked if c in ideal and c not in b.held)
    real = sl._thesis_broken
    monkeypatch.setattr(sl, "_thesis_broken", lambda c, *a: "跌破 60 日線，投信加外資連 5 日淨賣超" if c == x else real(c, *a))
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW, ranking=lagging)
    assert x in day.ctx.thesis_broken and x in unbuyable(day.ctx)
    assert x not in _Builder(day.ctx, "neutral").ideal()[0]


# ---- a name sold on its drawdown is not bought back while it stays down (11/4 acceptance) --------------------------

def _sold_world():
    import pandas as pd

    from agent.features.history import History
    idx = [date(2026, 10, 27), date(2026, 10, 28), date(2026, 11, 3)]
    closes = pd.DataFrame({"X": [100.0, 90.0, 80.0], "Y": [50.0, 50.0, 50.0]}, index=idx)
    return History(closes, closes.copy(), closes * 1e6)


def _record(trade_date, since):
    return {"status": "ok", "trade_date": trade_date, "holdings_since": since}


def test_a_name_sold_in_the_last_five_trade_dates_keeps_its_entry_price():
    """2360, held 15% under its entry and lagging the index, was sold by the rebuild; the next day it was not held,
    so the drawdown test no longer applied, and it was bought back (and broke again once held)."""
    from types import SimpleNamespace

    from agent.features.shortlist import Bench, entry_prices, thesis_broken
    journal = [_record("2026-11-03", {"X": "2026-10-27", "Y": "2026-10-28"}),
               _record("2026-11-04", {"Y": "2026-10-28"})]                      # X sold on 11/4
    entry = entry_prices(journal, _sold_world(), {"Y"})
    assert entry == {"Y": 50.0, "X": 100.0}
    down = SimpleNamespace(raw={}, above_ma60=True, prev_close=80.0, ret20=-0.10)
    assert thesis_broken({"X"}, {"X": down}, [], entry, Bench(0.0)) == {"X"}


def test_a_name_sold_more_than_five_trade_dates_ago_is_tested_like_any_other():
    from agent.features.shortlist import entry_prices
    journal = [_record("2026-10-27", {"X": "2026-10-27"})] + [
        _record(d, {}) for d in ("2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03")]
    assert entry_prices(journal, _sold_world(), set()) == {}


def test_cash_above_the_lag_range_goes_back_in_although_every_gap_is_inside_the_band(tmp_path, monkeypatch):
    """11/4 acceptance: after the refill day the cash was 4.24%, every name under its target by less than the
    no-trade band (4938 by 0.78 points, 3443 by 0.36), and the refill waited for 4.5% (the range's 3% plus the band's
    1.5 points): 2% of the book stayed in cash for good."""
    from agent.day import prepare_day
    from agent.features.rebuild import reserve
    from tests.test_review_lag_offense import D27, D28, _write_book
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    ideal, _ = _Builder(day.ctx, "neutral").ideal()
    k, px = (1 - 0.042) / sum(ideal.values()), day.prev_close
    _write_book(tmp_path, {c: (round(w * k * 1e9 / px[c] / 1000) * 1000, px[c]) for c, w in ideal.items()}, 0.042e9)
    reserve(paths.memory_dir, D27, NOW, {"mode": "prelim"})                 # the rebuild used: an ordinary lag day
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    assert day.rank.mode == "lag" and not day.ctx.rebuild
    b = _Builder(day.ctx, "neutral")
    final, _ = b.trade(*b.ideal())
    assert 0.04 < 1 - sum(b.w0.values()) < 0.045
    assert 1 - sum(final.values()) <= 0.03 + 1e-9, (1 - sum(final.values()), b.notes)


def _count_day(tmp_path, monkeypatch, crowd: bool):
    """An ordinary lag day whose version sells six one-lot slivers of old names, buys the two best-ranked cores and
    trades over the 15% cap, so tails must keep the count. `crowd`: the best names to add sit in a group with no room
    left for a 0.8% tail (11/4 acceptance: the tails went into the full PCB and server groups)."""
    import agent.day as day_mod
    from agent.day import prepare_day
    from agent.features.baselines import GROUP_MARGIN
    from agent.features.rebuild import reserve
    from tests.test_review_lag_offense import D27, D28, _write_book
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    b0 = _Builder(day.ctx, "neutral")
    ideal, roles = b0.ideal()
    px = day.prev_close
    cores = sorted((c for c, r in roles.items() if r == "core"), key=lambda c: b0.ranks[c])[:2]   # bought today
    tails = sorted((c for c, r in roles.items() if r == "tail"), key=lambda c: -b0.ranks[c])[:4]   # not bought today
    weak = [c for c in reversed(b0.ranked) if c not in ideal and c in px][:6]                     # sold today
    book = {c: (round(w * 1e9 / px[c] / 1000) * 1000, px[c]) for c, w in ideal.items() if c not in cores + tails}
    book |= {c: (1000, px[c]) for c in weak}
    _write_book(tmp_path, book, 1e9 - sum(n * p for n, p in book.values()))
    reserve(paths.memory_dir, D27, NOW, {"mode": "prelim"})
    crowded, group = [], None
    if crowd:
        use = b0._group_use(ideal)
        untouched = {g for g in use if not any(b0.U[c].theme_group == g for c in tails + weak)}   # held as the ideal
        group = max(untouched, key=lambda g: (use[g], g))
        crowded = [c for c in b0.ranked if c not in ideal and c not in book and b0._buyable(c)][:4]
        real_s, real_u = day_mod.load_strategy, day_mod.load_universe
        cap = use[group] + GROUP_MARGIN + 0.004                       # 0.4% of room: no 0.8% tail fits

        def strategy():
            s = real_s()
            s["theme_group_cap"] = dict(s["theme_group_cap"]) | {"default": cap}
            return s
        monkeypatch.setattr(day_mod, "load_strategy", strategy)
        monkeypatch.setattr(day_mod, "load_universe", lambda: {c: replace(i, theme_group=group) if c in crowded else i
                                                               for c, i in real_u().items()})
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    assert day.rank.mode == "lag" and not day.ctx.rebuild and len(day.dp.tradable_shares) == 22
    return day, crowded, group


@pytest.mark.parametrize("crowd", [False, True])
def test_tails_that_keep_the_count_survive_the_turnover_cap(tmp_path, monkeypatch, crowd):
    """11/4 acceptance (the rebuild capped at 80%): slivers of old names, one lot each, were sold, the version added
    0.8% tails to keep 21 holdings, the turnover cap scaled them to under the 0.8% sliver floor and dropped them,
    and the version held 15 names: every regime failed E_COUNT, and the hold version went in two days running. The
    tails it added went into full groups too, which freezes every buy in the group."""
    from agent.day import gate_context
    from agent.risk.gate import run_gate
    day, crowded, group = _count_day(tmp_path, monkeypatch, crowd)
    bl = day.baselines["neutral"]
    assert any("scaled to 15%" in n for n in bl.notes) and any("to keep 21 holdings" in n for n in bl.notes), bl.notes
    count = sum(1 for n in bl.target_shares.values() if n > 0)
    codes = {e.code for e in run_gate(gate_context(day, "neutral", None, bl.compliance), bl.target_shares)}
    assert count >= 21 and not codes & {"E_COUNT", "E_THEME_GROUP"}, (count, sorted(codes), bl.notes)
    assert not any(n.startswith(f"{c} added as a tail") for c in crowded for n in bl.notes), (group, bl.notes)


# ---- 11/4 acceptance, the two left over: the cash a hair-over group froze, and the rebuild day's own count ----------

def _group_of_three(b):
    group = b.U["3131"].theme_group
    names = sorted((c for c in b.U if b.U[c].theme_group == group and c in b.ranks), key=lambda c: b.ranks[c])[:3]
    assert len(names) == 3, names
    return names, b._group_cap() - 0.005             # GROUP_MARGIN: the ideal fills a group to exactly this


def test_a_group_a_hair_over_its_margin_trims_the_growth_instead_of_freezing_it(lag_day):
    """11/4 acceptance, the days after the rebuild: 2376 stayed at 8.64% (its 8.63% target inside the band), the server
    group came to 19.51% against 19.5%, and every buy in it froze: 4938 0.78 points and three tails under target, and
    the cash stayed at 4.24%. Only the excess comes off the growth, the worst-ranked first."""
    b = _Builder(lag_day.ctx, "neutral")
    (still, grow, tail), room = _group_of_three(b)
    b.w0 = {still: 0.0864, grow: 0.0769, tail: 0.0068}
    final = {still: 0.0864, grow: room - 0.0864 - 0.008 + 0.0001, tail: 0.008}
    out = b._respect_buckets(dict(final), {})
    assert sum(out.values()) == pytest.approx(room, abs=1e-9)
    assert out[still] == 0.0864 and out[grow] == pytest.approx(final[grow], abs=1e-12)
    assert out[tail] == pytest.approx(0.008 - 0.0001, abs=1e-9)


def test_a_group_over_its_margin_without_the_growth_still_freezes_it(lag_day):
    b = _Builder(lag_day.ctx, "neutral")
    (still, grow, tail), room = _group_of_three(b)
    b.w0 = {still: room - 0.0059, grow: 0.003, tail: 0.004}           # young holdings over the cap: nothing grows
    out = b._respect_buckets({still: room - 0.0059, grow: 0.004, tail: 0.006}, {})
    assert out == b.w0


def test_the_rebuild_keeps_24_holdings_so_four_unfilled_new_buys_still_leave_20(lag_day):
    """11/4 acceptance: the rebuild bought 9 new names into 22 holdings, and 3 of them unfilled would have left 19 on
    the day, under the contest's 20. The rebuild fills the count to the 24 maximum, with the best-ranked holdings it
    drops first (a sale cut to a tail needs no fill), so 4 new buys can go unfilled."""
    from agent.day import program_version
    from agent.risk.simulate import derive_orders, simulate
    day = lag_day
    v = program_version(day)
    assert day.ctx.rebuild and v.status == "ok" and v.version == "program", v.issues
    bl, cur = day.baselines[v.regime_used], day.dp.tradable_shares
    held = [c for c, n in v.target_shares.items() if n > 0]
    assert len(held) == 24, (len(held), bl.notes)
    assert {"3163", "6239"} <= set(held) and any(n.startswith("3163 kept as a tail") for n in bl.notes), bl.notes
    new = sorted((c for c in held if c not in cur), key=lambda c: -(day.feats[c].adv20 or 0.0))
    px = {c: 0.0 for c in cur} | day.dp.prices_from_pack | day.prev_close
    orders = [o for o in derive_orders(v.target_shares, cur) if o.ticker not in set(new[-4:])]
    sim = simulate(day.dp.account.cash, cur, px, orders, day.rules["fee_rate"], day.rules["sell_tax_rate"])
    assert sim.holdings_count_after >= 20



def _past_rank_20(ctx, broken=()):
    import copy
    b = _Builder(_rebuilding(replace(ctx, thesis_broken=set(ctx.thesis_broken) | set(broken))), "neutral")
    b.S = copy.deepcopy(b.S)
    b.S["structure"]["sell_rank_min"] = 20                     # 3163 (23) and 6239 (26) are past it now
    final = b._rebalance(*b.ideal())
    return b, final


def test_the_rebuild_buffer_buys_no_new_name_an_ordinary_day_would_sell(lag_day):
    """11/4 acceptance: the two tails bought over 22 were ranked past sell_rank_min, and the next day sold them again."""
    b, _ = _past_rank_20(lag_day.ctx, broken={"3163", "6239"})
    added = [n.split()[0] for n in b.notes if "added as a tail name to keep 24" in n]
    assert all(b.ranks[c] <= 20 for c in added), (added, b.notes)


def test_the_rebuild_buffer_keeps_a_holding_it_would_sell_out_whatever_its_rank(lag_day):
    """11/4 real data: the names past the rank, and every name ranked within it, had broken theses but three unranked
    holdings (1216, 3045, 4904): cut to a tail they need no fill, and an ordinary day sells them next."""
    b, final = _past_rank_20(lag_day.ctx)
    assert final["3163"] == b.tail and final["6239"] == b.tail, b.notes
    assert sum(1 for c, w in final.items() if b._holds(c, w)) == 24


def _refill_day(tmp_path, monkeypatch):
    """The day after a rebuild: the ideal held at 95.8%, cash 4.2%, the rebuild used."""
    from agent.day import prepare_day
    from agent.features.rebuild import reserve
    from tests.test_review_lag_offense import D27, D28, _write_book
    from tests.world_helpers import NOW
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    ideal, _ = _Builder(day.ctx, "neutral").ideal()
    k, px = (1 - 0.042) / sum(ideal.values()), day.prev_close
    _write_book(tmp_path, {c: (round(w * k * 1e9 / px[c] / 1000) * 1000, px[c]) for c, w in ideal.items()}, 0.042e9)
    reserve(paths.memory_dir, D27, NOW, {"mode": "prelim"})
    return prepare_day(D28, paths, fetchers, NOW, ranking=lagging)


def _cash_after(b, shares):
    from agent.risk.simulate import derive_orders, simulate
    R = b.ctx.rules
    return simulate(b.ctx.dp.account.cash, b.current, b.value, derive_orders(shares, b.current), R["fee_rate"],
                    R["sell_tax_rate"]).cash_ratio_after


def test_cash_over_the_lag_range_after_whole_lots_rounds_the_short_buys_up(tmp_path, monkeypatch):
    """11/4 acceptance, the days after the rebuild: 3.08% in cash for good, each buy rounded to the nearest lot (3443,
    a lot of 0.75%, short by 0.36 points). Over the range top, the buys short the most get one lot more each."""
    day = _refill_day(tmp_path, monkeypatch)
    b = _Builder(day.ctx, "neutral")
    final, compliance = b.trade(*b.ideal())
    shares = b._round_up_idle(dict(b.current), dict(final), compliance)      # every buy short: the cash at 4.2%
    assert _cash_after(b, dict(b.current)) > 0.04
    assert 0.015 <= _cash_after(b, shares) <= 0.03 + 1e-9, b.notes
    up = [c for c in shares if shares[c] > b.current.get(c, 0)]
    assert up and all((shares[c] - 1000) * b.px[c] / b.nav < final[c] for c in up)        # one lot past the target at most
    assert any("rounded up" in n for n in b.notes)


def test_a_lot_the_next_days_band_would_sell_is_not_rounded_up(lag_day):
    b = _Builder(lag_day.ctx, "neutral")
    assert b._band_keeps(0.0039, 0.0485)             # 3443: one lot of 0.75% over a 4.85% target by 0.39 points
    assert not b._band_keeps(0.0052, 0.008)          # 3653: one lot of 0.66% over a 0.8% tail by 0.52 points


def test_no_rounding_up_on_the_rebuild_day(lag_day):
    b = _Builder(lag_day.ctx, "neutral")
    final, compliance = b.trade(*b.ideal())
    assert lag_day.ctx.rebuild and b._round_up_idle(dict(b.current), dict(final), compliance) == b.current
