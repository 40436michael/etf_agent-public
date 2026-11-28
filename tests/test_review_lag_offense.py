"""落後模式進攻版（lag-offense，f34251a）獨立審查的重現測試（2026-11-03）。

報告：docs/audit/lag-offense-review-2026-11-03.md，字母編號和報告一致。原本每個測試都是 xfail(strict=True)；
11/3 晚上全部修好，標記已拿掉，現在是回歸測試（A、G 兩個測試的調整見報告最後的「修正狀態」）。

前置條件用 `require()`（`pytest.fail`）檢查：前置條件不成立時直接報錯。所有測試都只用測試資料，不連網、不呼叫真的
claude、不發通知（tests/conftest.py）。
"""
import json
from dataclasses import replace
from datetime import date

import pytest

import agent.day as day_mod
import agent.run_daily as rd
from agent.day import gate_context, prepare_day, program_version
from agent.features.baselines import GROUP_MARGIN, _Builder
from agent.features.rank import RankState, rank_state
from agent.features.rebuild import load_rebuild_log, rebuild_state, reserve
from agent.journal import load_journal
from agent.risk.gate import GateError, run_gate
from agent.risk.simulate import derive_orders, simulate
from tests.test_rank import CFG, DAYS, _lag_world
from tests.world_helpers import NOW, FakeFlowPortal, write_pack

D27, D28 = date(2026, 10, 27), date(2026, 10, 28)
LAG_CASH = 0.0225                      # 落後結構現金區間 [1.5%, 3%] 的中點


def require(condition: bool, message: str) -> None:
    """測試情境本身的前置條件；不成立時直接報錯，不算預期失敗。"""
    if not condition:
        pytest.fail(f"前置條件不成立：{message}")


# ---- 測試世界 ------------------------------------------------------------------------------------------------------

def _write_book(tmp_path, held: dict[str, tuple[int, float]], cash: float) -> None:
    """把 10/28 的資料包改成這組持股（股數、收盤價）和現金，其餘照 fixture。"""
    nav = cash + sum(n * p for n, p in held.values())
    holdings = [{"code": c, "shares": n, "receivable_shares": 0, "close_price": p, "tradable_weight": round(n * p / nav, 6)}
                for c, (n, p) in sorted(held.items())]
    account = {"cash": cash, "cash_ratio_tradable": round(cash / nav, 6), "nav_tradable": nav, "aum": nav,
               "receivable_cash": 0.0, "holdings_count": len(holdings)}
    write_pack(tmp_path, "spec_3_1.json", team_id="TEAM_11291", account=account, holdings=holdings)


def _book_world(tmp_path, monkeypatch, keep: int):
    """落後世界，10/28 的持股改成像 11/3：台積電 22%、現金 8.9%，落後理想組合裡的 `keep` 檔只有目標的三分之一，其餘是
    理想組合不要的股票。keep 10 需要約 112% 的換手（11/3 預演 110%），keep 5 約 133%，keep 0 約 163%。"""
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    b = _Builder(day.ctx, "neutral")
    ideal, _ = b.ideal()
    px = day.prev_close
    names = {"2330": 0.22}
    for c in [c for c in sorted(ideal, key=lambda c: -ideal[c]) if c != "2330"][:keep]:
        names[c] = ideal[c] / 3
    others = [c for c in reversed(b.ranked) if c not in ideal and c in px][: 22 - len(names)]
    rest = 1 - 0.089 - sum(names.values())
    names |= {c: rest / len(others) for c in others}
    _write_book(tmp_path, {c: (int(w * 1e9 / px[c] / 1000) * 1000, px[c]) for c, w in names.items()}, 0.089e9)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    require(day.rank.mode == "lag" and day.ctx.rebuild, "落後模式、重建額度可用")
    return paths, fetchers, lagging, day


def _after_rebuild(tmp_path, monkeypatch):
    """keep 10 的重建版本，以計算它的收盤價成交（權重就是重建留下的樣子），重建額度記為已用，再建一次同一個交易日：
    從重建後的持股出發的一般落後日。"""
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 10)
    v = program_version(day)
    require(v.version == "program" and v.status == "ok", "重建版本通過閘門與自我檢查")
    dp = day.dp
    px = {c: 0.0 for c in dp.tradable_shares} | dp.prices_from_pack | day.prev_close
    sim = simulate(dp.account.cash, dp.tradable_shares, px, derive_orders(v.target_shares, dp.tradable_shares),
                   day.rules["fee_rate"], day.rules["sell_tax_rate"])
    require(sim.gross_trade_ratio > 1.0 and sim.cash_ratio_after > 0.10,
            f"像 11/3 預演（送出 102%、現金 10.75%）：送出 {sim.gross_trade_ratio:.1%}、現金 {sim.cash_ratio_after:.1%}")
    _write_book(tmp_path, {c: (n, px[c]) for c, n in sim.shares_after.items() if n > 0}, sim.cash_after)
    reserve(paths.memory_dir, D27, NOW, {"mode": "prelim"})                  # 已結算為 executed：已用
    day2 = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    require(day2.rank.mode == "lag" and not day2.ctx.rebuild, "隔天是一般的落後日")
    return v, sim, day2


@pytest.fixture
def lag_day(tmp_path, monkeypatch):
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    require(day.rank.mode == "lag" and day.ctx.rebuild, "落後模式、重建額度可用")
    return day


def _evening(tmp_path, monkeypatch):
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    return paths, fetchers, lagging, FakeFlowPortal(window_open=True, trading_day="2026-10-28", ranking=lagging)


def _failing_gate(monkeypatch, when):
    real = day_mod.run_gate
    monkeypatch.setattr(day_mod, "run_gate", lambda ctx, target: [GateError("E_TEST", "x", 1, "0", "review")]
                        if when(ctx) else real(ctx, target))


# ---- 嚴重 ----------------------------------------------------------------------------------------------------------

def test_review_c_the_rebuild_cash_buffer_is_invested_on_the_following_days(tmp_path, monkeypatch):
    v, sim, day2 = _after_rebuild(tmp_path, monkeypatch)
    b = day2.baselines[v.regime_used]
    assert b.est_cash_ratio <= 0.05, (f"重建後的一般落後日仍預估現金 {b.est_cash_ratio:.1%}"
                                      f"（落後目標 {LAG_CASH:.2%}，換手上限 15%）")


# ---- 重要 ----------------------------------------------------------------------------------------------------------

def test_review_d_a_keep_the_anchor_llm_decision_passes_the_day_after_the_rebuild(tmp_path, monkeypatch):
    from agent.llm_stage import run_llm_version
    from tests.llm_helpers import FakeRunner, decision_for, ok
    v, sim, day2 = _after_rebuild(tmp_path, monkeypatch)
    v2 = program_version(day2)
    out = run_llm_version(day2, v2, runner=FakeRunner([ok(decision_for(day2)) for _ in range(6)]))
    assert out.status == "ok", (out.error_kind, [sorted({e.get("code") for e in g}) for g in out.gate_log])


def test_review_a_the_rebuild_buys_every_core_in_full(lag_day):
    b = _Builder(lag_day.ctx, "neutral")
    ideal, roles = b.ideal()
    final, _ = b.trade(ideal, roles)
    require(any(n.startswith("rebuild:") for n in b.notes), "重建日")
    # 修正後重建交易量變大，交割緩衝會把每筆買進等比例縮成 k 倍（規格接受）；族群凍結則讓買進變成 0
    k = next((float(n.split()[3]) for n in b.notes if n.startswith("buys scaled by")), 1.0)
    short = {c: (round(b.w0.get(c, 0.0), 4), round(ideal[c], 4), round(final.get(c, 0.0), 4))
             for c, r in roles.items() if r == "core" and c not in b.frozen
             and final.get(c, 0.0) < b.w0.get(c, 0.0) + k * (ideal[c] - b.w0.get(c, 0.0)) - 0.001}
    assert not short, f"重建日沒有買足的核心股（原權重、目標、送出）：{short}"


@pytest.mark.parametrize("keep", [5, 0])
def test_review_b_a_big_rebuild_still_fits_the_gate_cash_band(tmp_path, monkeypatch, keep):
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, keep)
    reg = day.regime.suggested
    b = day.baselines[reg]
    codes = [e.code for e in run_gate(gate_context(day, reg, None, b.compliance), b.target_shares)]
    assert "E_CASH_BAND" not in codes, (codes, b.notes)


def test_review_e_one_high_volatility_core_keeps_the_lag_ideal_closed(lag_day):
    broken = {}
    for regime in ("risk_on", "neutral", "risk_off"):
        _, roles = _Builder(lag_day.ctx, regime).ideal()
        for core in [c for c, r in roles.items() if r == "core"]:
            ctx = replace(lag_day.ctx, features={c: (replace(f, vol20=0.8) if c == core else f)
                                                 for c, f in lag_day.ctx.features.items()})
            b = _Builder(ctx, regime)
            ideal, _ = b.ideal()
            cash = 1 - sum(ideal.values())
            if abs(cash - LAG_CASH) > 0.005 and not any("left in cash" in n for n in b.notes):
                broken[(regime, core)] = round(cash, 4)
    assert not broken, f"一檔高波動核心時落後理想組合的現金（目標 {LAG_CASH}）：{broken}"


def test_review_e_the_lag_ideal_keeps_the_group_margin(lag_day):
    _, roles = _Builder(lag_day.ctx, "risk_on").ideal()
    require(roles.get("6274") == "core" and roles.get("4938") == "core", "fixture 的 6274、4938 是偏多的核心股")
    universe = dict(lag_day.ctx.universe)
    for c in ("6274", "4938"):
        universe[c] = replace(universe[c], theme_group="PCB/CCL/載板")
    b = _Builder(replace(lag_day.ctx, universe=universe), "risk_on")
    ideal, _ = b.ideal()
    over = {g: round(u, 4) for g, u in b._group_use(ideal).items() if u > 0.20 - GROUP_MARGIN + 1e-9}
    assert not over, over


# ---- 輕微 ----------------------------------------------------------------------------------------------------------

def test_review_f_a_rebuild_that_fails_the_self_check_falls_back(tmp_path, monkeypatch, quiet_notifications):
    paths, fetchers, lagging, portal = _evening(tmp_path, monkeypatch)
    real = day_mod.assemble_version

    def assemble(day, used, baseline, target, *a, **k):
        v = real(day, used, baseline, target, *a, **k)
        return replace(v, status="failed", issues=["HOLDINGS_COUNT: review"]) if day.ctx.rebuild else v

    monkeypatch.setattr(day_mod, "assemble_version", assemble)
    out = rd.run_prelim(D28, paths, fetchers, NOW, portal=portal, llm=False)
    rec = load_journal(paths.memory_dir)[-1]
    assert out.status == "ok" and portal.submitted, (out.status, out.issues)
    assert rec["status"] == "ok" and rec["lag_rebuild"] is False


def test_review_g_a_voided_rebuild_is_released_on_a_day_that_is_not_lagging(tmp_path, monkeypatch):
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    pack = paths.inbox_dir / "DataPack_210_2026-10-28.json"
    d = json.loads(pack.read_text(encoding="utf-8"))
    d["prev_day_orders"] = {"outcome": "voided", "void_reasons": ["dplan_round_lot"], "excluded_codes": []}
    pack.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    reserve(paths.memory_dir, D27, NOW, {"mode": "prelim"})                 # 10/27 的重建，平台整批作廢
    day = prepare_day(D28, paths, fetchers, NOW)                             # 沒有排行榜：接近門檻模式
    require(day.rank.mode == "near" and day.dp.prev_outcome == "voided", "接近門檻模式、資料包說 10/27 作廢")
    log = load_rebuild_log(paths.memory_dir)
    assert rebuild_state(log, date(2026, 10, 29), D28, "executed", None) == "released", log


def test_review_h_the_morning_after_a_fallback_evening_may_ask_claude(tmp_path, monkeypatch, quiet_notifications):
    from agent.morning import Trigger
    paths, fetchers, lagging, portal = _evening(tmp_path, monkeypatch)
    _failing_gate(monkeypatch, lambda ctx: ctx.rebuild)
    rd.run_prelim(D28, paths, fetchers, NOW, portal=portal, llm=False)
    require(load_journal(paths.memory_dir)[-1]["lag_rebuild"] is False and load_rebuild_log(paths.memory_dir) == [],
            "前一晚改送一般的落後版本，沒有保留")
    monkeypatch.setattr(rd, "morning_triggers", lambda *a, **k: [Trigger("sox", "費半 -5.0%")])
    called = []
    out = rd.run_final(D28, paths, fetchers, NOW, portal=portal, sleep_fn=lambda s: None, llm=True,
                       runner=lambda *a, **k: called.append(1) or (_ for _ in ()).throw(RuntimeError("no claude")))
    assert called, out.notes


def test_review_i_the_rebuild_gate_errors_are_kept(tmp_path, monkeypatch, quiet_notifications):
    paths, fetchers, lagging, portal = _evening(tmp_path, monkeypatch)
    _failing_gate(monkeypatch, lambda ctx: ctx.rebuild)
    rd.run_prelim(D28, paths, fetchers, NOW, portal=portal, llm=False)
    rec = load_journal(paths.memory_dir)[-1]
    require(rec["status"] == "ok" and rec["lag_rebuild"] is False, "已改送一般的落後版本")
    gate = (paths.runs_dir / "2026-10-28" / "prelim" / "gate.json").read_text(encoding="utf-8")
    assert "E_TEST" in gate or "E_TEST" in " ".join(rec["notes"])


def test_review_j_a_dry_run_sees_the_rebuild_reservations(tmp_path, monkeypatch):
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    reserve(paths.memory_dir, D27, NOW, {"mode": "prelim"})
    scratch = rd._dry_run_paths(paths, "review")
    assert load_rebuild_log(scratch.memory_dir) == load_rebuild_log(paths.memory_dir)


def test_review_k_nothing_is_rebuilt_on_the_final_day(tmp_path, monkeypatch, quiet_notifications):
    paths, fetchers, lagging, portal = _evening(tmp_path, monkeypatch)
    rules = rd.load_rules() | {"trading_days": ["2026-10-27", "2026-10-28"]}      # 10/28 是比賽最後一天
    monkeypatch.setattr(day_mod, "load_rules", lambda: rules)
    monkeypatch.setattr(rd, "load_rules", lambda: rules)
    rd.run_prelim(D28, paths, fetchers, NOW, portal=portal, llm=False)
    rec = load_journal(paths.memory_dir)[-1]
    require(rec["rank"]["mode"] == "lag" and rec["status"] == "ok", "最後一天、落後模式、版本已送出")
    assert load_rebuild_log(paths.memory_dir) == [] and not any(t == "落後模式重建" for _, t, _ in quiet_notifications)


def test_review_l_z_of_exactly_one_half_keeps_the_lag_mode(monkeypatch):
    import agent.features.rank as rank_mod
    monkeypatch.setattr(rank_mod, "_rank_state", lambda *a, **k: RankState("near", 0.5, 1e9, 1.01e9, 0.007, 14, None))
    assert rank_state({}, [], DAYS, date(2026, 11, 9), CFG, prev_mode="lag").mode == "lag"


def test_review_m_a_board_that_cannot_be_read_does_not_say_the_strategy_is_kept(monkeypatch):
    state = rank_state(None, [], DAYS, date(2026, 11, 9), CFG, prev_mode="lag")
    require(state.mode == "lag", "遲滯維持落後模式")
    assert "維持原策略" not in (state.note or ""), state.note
