"""落後模式進攻版第二輪獨立審查的重現測試（2026-11-04）。

對象：`git diff 4b5644d..lag-offense`（f6a6d06、2f875d3、54eaeb2、f294a8f、aade529、1610f55、75f88e6）。
報告：docs/audit/lag-offense-review-2-2026-11-04.md，編號（N1–N5）和報告一致。

原本每個測試都是 xfail(strict=True)；11/3 晚上全部修好，標記已拿掉，現在是回歸測試。前置條件用 `require()`
（`pytest.fail`）檢查：前置條件不成立時直接報錯。所有測試都只用測試資料，不連網、不呼叫真的 claude、不發通知（tests/conftest.py）。
"""
from dataclasses import replace
from datetime import date

import pytest

import agent.day as day_mod
from agent.day import gate_context, prepare_day, program_version
from agent.features.baselines import _Builder
from agent.features.rebuild import reserve
from agent.risk.gate import GateError, run_gate
from agent.risk.simulate import derive_orders, simulate
from tests.test_review_lag_offense import _book_world, _write_book
from tests.world_helpers import NOW

D27, D28 = date(2026, 10, 27), date(2026, 10, 28)
SHRUNK = "rebuild scaled to fit the gate's cash band"


def require(condition: bool, message: str) -> None:
    """測試情境本身的前置條件；不成立時直接報錯，不算預期失敗。"""
    if not condition:
        pytest.fail(f"前置條件不成立：{message}")


def _count(shares: dict[str, int]) -> int:
    return sum(1 for n in shares.values() if n > 0)


def _codes(day, regime: str) -> list[str]:
    b = day.baselines[regime]
    return sorted({e.code for e in run_gate(gate_context(day, regime, None, b.compliance), b.target_shares)})


def _next_day(tmp_path, monkeypatch, keep: int, unfilled, extra: dict | None = None):
    """`_book_world(keep)` 的重建版本以計算時的收盤價成交，但 `unfilled(新買的代號清單)` 選出的新股整天沒成交
    （平台排除、其餘照常成交），`extra` 是另外持有的股票（代號: (股數, 收盤價)）；重建額度記為已用，再建同一個交易日：
    重建隔天的一般落後日。"""
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, keep)
    v = program_version(day)
    require(v.version == "program" and v.status == "ok", "重建版本通過閘門與自我檢查")
    dp = day.dp
    px = {c: 0.0 for c in dp.tradable_shares} | dp.prices_from_pack | day.prev_close
    new = [c for c, n in v.target_shares.items() if n > 0 and c not in dp.tradable_shares]
    skip = set(unfilled(new, day, v))
    orders = [o for o in derive_orders(v.target_shares, dp.tradable_shares) if o.ticker not in skip]
    sim = simulate(dp.account.cash, dp.tradable_shares, px, orders, day.rules["fee_rate"], day.rules["sell_tax_rate"])
    book = {c: (n, px[c]) for c, n in sim.shares_after.items() if n > 0} | (extra or {})
    _write_book(tmp_path, book, sim.cash_after - sum(n * p for n, p in (extra or {}).values()))
    reserve(paths.memory_dir, D27, NOW, {"mode": "prelim"})                  # 已結算為 executed：已用
    day2 = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    require(day2.rank.mode == "lag" and not day2.ctx.rebuild, "隔天是一般的落後日")
    return day, v, day2


def _least_liquid(k: int):
    return lambda new, day, v: sorted(new, key=lambda c: -day.feats[c].adv20)[-k:]


# ---- 重要 ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("keep", [0, 4])
def test_review2_n1_a_shrunk_rebuild_keeps_21_to_24_holdings(tmp_path, monkeypatch, keep):
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, keep)
    reg = day.regime.suggested
    b = day.baselines[reg]
    require(any(n.startswith(SHRUNK) for n in b.notes), f"重建放不進現金帶、已縮小：{b.notes}")
    count, codes = _count(b.target_shares), _codes(day, reg)
    assert 21 <= count <= 24 and "E_COUNT" not in codes, \
        f"縮小後的重建版本 {count} 檔、閘門 {codes}；{[n for n in b.notes if n.startswith('rebuild')]}"


def test_review2_n1_a_shrunk_rebuild_keeps_the_group_cap(tmp_path, monkeypatch):
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 6)
    b = day.baselines["risk_on"]
    require(any(n.startswith(SHRUNK) for n in b.notes), f"偏多的重建已縮小：{b.notes}")
    codes = _codes(day, "risk_on")
    assert "E_THEME_GROUP" not in codes, (codes, [n for n in b.notes if n.startswith("rebuild")])


def test_review2_n2_twenty_holdings_with_a_binding_cap_still_reach_21(tmp_path, monkeypatch):
    day, v, day2 = _next_day(tmp_path, monkeypatch, 5, _least_liquid(2))     # 縮小的重建，最不活絡的 2 檔新股沒成交
    require(_count(day2.dp.tradable_shares) == 20, "重建隔天剛好 20 檔")
    require(all(any("scaled to 15%" in n for n in b.notes) for b in day2.baselines.values()), "三種盤勢的換手上限都有作用")
    v2 = program_version(day2)
    assert v2.version == "program" and 21 <= _count(v2.target_shares) <= 24, \
        (v2.version, _count(v2.target_shares), {r: _codes(day2, r) for r in day2.baselines})


def test_review2_n3_an_off_list_holding_does_not_leave_the_restored_book_short(tmp_path, monkeypatch):
    day, v, day2 = _next_day(tmp_path, monkeypatch, 10, lambda new, d, v: new, extra={"9999": (10000, 50.0)})
    require(_count(day2.dp.tradable_shares) == 12 and "9999" in day2.prev_close and "9999" not in day2.universe,
            "新股全部沒成交（剩 11 檔），另持有一檔有收盤價的清單外股票")
    v2 = program_version(day2)
    assert v2.status == "ok" and 21 <= _count(v2.target_shares) <= 24, \
        (v2.version, v2.status, _count(v2.target_shares), v2.issues[:1])


# 11/4 起重建補到 24 檔（4 檔沒成交仍有 20 檔），要多 2 檔沒成交才會低於 20 檔
@pytest.mark.parametrize("unfilled", [5, 6])
def test_review2_n3_the_hold_version_keeps_the_count_after_three_or_four_unfilled_buys(tmp_path, monkeypatch, unfilled):
    from tests.test_lag_offense import _unfilled_next_day
    day2 = _unfilled_next_day(tmp_path, monkeypatch, unfilled)                # 作者的世界：最不活絡的新股沒成交
    require(_count(day2.dp.tradable_shares) < 20, "重建隔天低於 20 檔")
    monkeypatch.setattr(day_mod, "run_gate", lambda ctx, target: [GateError("E_TEST", "x", 1, "0", "review")])
    v = program_version(day2)                                                  # 三種盤勢都沒過閘門：續抱版
    require(v.version == "hold", "續抱版")
    assert v.status == "ok" and _count(v.target_shares) >= 21, (v.status, _count(v.target_shares), v.issues[:1])


# ---- 輕微 ----------------------------------------------------------------------------------------------------------

def test_review2_n4_a_thesis_broken_exit_is_sold_in_a_shrunk_rebuild(tmp_path, monkeypatch):
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 5)
    b0 = _Builder(day.ctx, "neutral")
    ideal0, _ = b0.ideal()
    exits = sorted((c for c in b0.w0 if c not in ideal0 and c in b0.U and c not in b0.frozen),
                   key=lambda c: b0.ranks.get(c, 10 ** 6))
    broken = exits[0]                                                          # 排名最好的一檔要清掉的舊股
    b = _Builder(replace(day.ctx, thesis_broken=set(day.ctx.thesis_broken) | {broken}), "neutral")
    ideal, roles = b.ideal()
    final, _ = b.trade(ideal, roles)
    require(any(n.startswith(SHRUNK) for n in b.notes) and broken not in ideal, "縮小的重建，論點失效的股票不在理想組合")
    assert final.get(broken, 0.0) <= 1e-9, f"{broken} 論點失效，原權重 {b.w0[broken]:.2%}，送出 {final.get(broken, 0.0):.2%}"


def test_review2_n5_the_shrunk_rebuild_notice_says_how_much_is_left(tmp_path, monkeypatch):
    from agent.run_daily import _rebuild_notice
    paths, fetchers, lagging, day = _book_world(tmp_path, monkeypatch, 5)
    v = program_version(day)
    notes = day.baselines[v.regime_used].notes
    note = next((n for n in notes if n.startswith(SHRUNK)), None)
    require(v.version == "program" and note is not None, "縮小的重建版本送出")
    left = note.rsplit(", ", 1)[1].split()[0]                                  # "… needed, 17.7% left for later days"
    msg = _rebuild_notice(day, v)
    assert left in msg, f"notes：{note}；通知：{msg}"
