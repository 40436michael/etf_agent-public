"""落後模式進攻版第三輪獨立審查的重現測試（2026-11-04）。

對象：`git diff 57ea181..lag-offense`（55d6b16 程式；35f347f、695a96d 文件）。
報告：docs/audit/lag-offense-review-3-2026-11-04.md，編號（P1–P3）和報告一致。

原本每個測試都是 xfail(strict=True)；11/3 深夜全部修好，標記已拿掉，現在是回歸測試（P2 的前置條件調整見報告附錄 B）。
前置條件用 `require()`（`pytest.fail`）檢查：前置條件不成立時直接報錯。所有測試都只用測試資料，不連網、不呼叫真的 claude、不發通知（tests/conftest.py）。
"""
from datetime import date

import pytest

import agent.run_daily as rd
from agent.day import gate_context, prepare_day, program_version
from agent.features.baselines import _Builder
from agent.risk.gate import run_gate
from tests.test_lag_offense import _failing_gate, _unfilled_next_day
from tests.test_rank import _lag_world
from tests.test_review_lag_offense import _write_book
from tests.world_helpers import NOW

D28 = date(2026, 10, 28)
SHRUNK = "rebuild scaled to fit the gate's cash band"
GROUP = "測試介面與設備"


def require(condition: bool, message: str) -> None:
    """測試情境本身的前置條件；不成立時直接報錯，不算預期失敗。"""
    if not condition:
        pytest.fail(f"前置條件不成立：{message}")


def _count(shares: dict[str, int]) -> int:
    return sum(1 for n in shares.values() if n > 0)


def _custom_book(tmp_path, monkeypatch, pick):
    """落後世界（10/28，重建額度可用），持股換成 `pick(builder, ideal)` 回傳的權重（台積電與其他股票），現金 8.9%。"""
    paths, fetchers, lagging = _lag_world(tmp_path, monkeypatch)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    b = _Builder(day.ctx, "neutral")
    ideal, _ = b.ideal()
    book = pick(b, ideal, day)
    px = day.prev_close
    _write_book(tmp_path, {c: (int(w * 1e9 / px[c] / 1000) * 1000, px[c]) for c, w in book.items()}, 0.089e9)
    day = prepare_day(D28, paths, fetchers, NOW, ranking=lagging)
    require(day.rank.mode == "lag" and day.ctx.rebuild, "落後模式、重建額度可用")
    return day


def _group_book(b, ideal, day):
    """像 11/3 的持股（台積電 22%、22 檔），但要清掉的舊股裡排名最好的 4 檔和理想組合的兩檔核心（6510、3131，目前
    只有目標的三分之一）同屬「測試介面與設備」。這個族群在交易前是 19.1%，沒有超過 20%。"""
    book = {"2330": 0.22, "6510": ideal["6510"] / 3, "3131": ideal["3131"] / 3}
    same = [c for c in b.ranked if c not in ideal and b.U[c].theme_group == GROUP and c not in day.ctx.thesis_broken][:4]
    worst = [c for c in reversed(b.ranked) if c not in ideal and c not in same][:22 - len(book) - len(same)]
    each = (1 - 0.089 - sum(book.values())) / (len(same) + len(worst))
    return book | {c: each for c in same + worst}


def _tsmc_passive_book(b, ideal, day):
    """`_book_world(4)` 的持股（需要約 139% 的換手，走縮小），但台積電 26%：超過 25% 上限，是被動超限。"""
    book = {"2330": 0.26}
    for c in [c for c in sorted(ideal, key=lambda c: -ideal[c]) if c != "2330"][:4]:
        book[c] = ideal[c] / 3
    worst = [c for c in reversed(b.ranked) if c not in ideal][:22 - len(book)]
    each = (1 - 0.089 - sum(book.values())) / len(worst)
    return book | {c: each for c in worst}


# ---- 重要 ----------------------------------------------------------------------------------------------------------

def test_review3_p1_a_shrunk_rebuild_keeps_the_group_cap_for_the_names_it_keeps(tmp_path, monkeypatch):
    day = _custom_book(tmp_path, monkeypatch, _group_book)
    b0 = _Builder(day.ctx, "neutral")
    before = sum(w for c, w in b0.w0.items() if c in b0.U and b0.U[c].theme_group == GROUP)
    require(before <= 0.20, f"交易前族群 {before:.1%}，沒有超過 20%")
    require(all(any(n.startswith(SHRUNK) for n in day.baselines[r].notes) for r in day.baselines), "三種盤勢都走縮小")
    codes = {r: sorted({e.code for e in run_gate(gate_context(day, r, None, bl.compliance), bl.target_shares)})
             for r, bl in day.baselines.items()}
    day2, v = rd._program_version(day)
    assert day2.ctx.rebuild and v.version == "program" and v.status == "ok", (codes, v.version, day2.notes[-2:])


# ---- 輕微 ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("unfilled", [7, 8])                     # 11/4 起重建補到 24 檔：原本的 5、6 檔再加 2
def test_review3_p2_the_hold_version_reaches_21_when_the_version_is_near_its_maximum(tmp_path, monkeypatch, unfilled):
    day2 = _unfilled_next_day(tmp_path, monkeypatch, unfilled)
    held = _count(day2.dp.tradable_shares)
    require(held == 24 - unfilled and day2.regime.suggested == "neutral", f"重建後 {held} 檔，建議盤勢中性")
    b = day2.baselines["neutral"]
    # 修正後補檔數先把版本裡本來就要買的新股改列為合規性交易，不再加額外的尾端，版本本身不會被推到 24 檔
    require(21 <= _count(b.target_shares) <= 24, f"中性版本本身 {_count(b.target_shares)} 檔")
    _failing_gate(monkeypatch, lambda ctx: True)                 # 三種盤勢都沒過閘門：送續抱版
    v = program_version(day2)
    require(v.version == "hold", "送續抱版")
    assert v.status == "ok" and _count(v.target_shares) >= 21, (v.status, _count(v.target_shares), v.issues[:1])


def test_review3_p3_the_shrunk_rebuild_notice_adds_up(tmp_path, monkeypatch):
    day = _custom_book(tmp_path, monkeypatch, _tsmc_passive_book)
    day2, v = rd._program_version(day)
    require(day2.ctx.rebuild and v.version == "program" and v.status == "ok", "重建版本送出")
    notes = day2.baselines[v.regime_used].notes
    require(any(n.startswith("2330 passive overweight") for n in notes) and any(n.startswith(SHRUNK) for n in notes),
            "台積電被動超限，重建走縮小")
    msg = rd._rebuild_notice(day2, v)
    pct = lambda s: float(s.split("（")[0].rstrip("%")) / 100              # noqa: E731
    need = pct(msg.split("需要的換手（", 1)[1].split("）", 1)[0] + "（")
    done = pct(msg.split("這次做 ", 1)[1].split("，", 1)[0] + "（")
    left = pct(msg.split("還差 ", 1)[1].split("，", 1)[0] + "（")
    assert abs(need - (done + left)) <= 0.005, msg
