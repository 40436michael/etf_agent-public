from datetime import date

import pytest

from agent.config import load_strategy
from agent.risk.active_share import (EtfTop, active_share, check_active_share, fix_active_share, load_etf_tops,
                                     our_top15)

CFG = load_strategy()["active_share"]
TODAY = date(2026, 10, 26)


def portfolio() -> dict[str, float]:
    """TSMC 21% plus 21 names; the top 15 by weight are 2330 and 1001–1014."""
    w = {"2330": 0.21}
    w |= {f"{1000 + i}": 0.05 for i in range(1, 15)}       # 1001–1014: 5% each
    w |= {f"{1100 + i}": 0.01 for i in range(1, 8)}        # 1101–1107: tail
    return w


def test_official_example():          # 競賽重點整理 §12.3：答案 10%
    a = {"2330": 0.20, "2454": 0.10, "2383": 0.08}
    b = {"2330": 0.18, "2454": 0.09, "3037": 0.09}
    assert active_share(a, b) == pytest.approx(0.10)


def test_our_top15_not_renormalized():
    w = {f"{1000 + i}": 0.04 for i in range(20)} | {"2330": 0.20}
    top = our_top15(w)
    assert len(top) == 15 and top["2330"] == 0.20 and sum(top.values()) == pytest.approx(0.76)


def test_check_flags_clone_and_diff_rule():
    w = portfolio()
    clone = EtfTop("00981A", TODAY, dict(our_top15(w)))
    far = EtfTop("00983A", TODAY, {"AAPL": 0.1, "MSFT": 0.1})
    flagged = check_active_share(w, [clone, far], CFG["min"], CFG["min_diff_names"])
    assert [f[0] for f in flagged] == ["00981A"] and flagged[0][1] == pytest.approx(0.0)
    # 權重差很多（AS 高）但只有 4 檔不同，也要標出
    similar = EtfTop("00985A", TODAY, {c: 0.0 for c in list(our_top15(w))[:11]} | {"9001": 0.3, "9002": 0.3,
                                                                                   "9003": 0.3, "9004": 0.3})
    flagged = check_active_share(w, [similar], CFG["min"], CFG["min_diff_names"])
    assert flagged and flagged[0][2] == 4 and flagged[0][1] >= 0.25


def test_load_and_stale(tmp_path):
    p = tmp_path / "active_etf_top15.csv"
    p.write_text("etf,as_of,ticker,weight\n00981A,2026-10-23,2330,0.095\n00981A,2026-10-23,2454,0.05\n"
                 "00982A,2026-10-15,2330,0.08\n", encoding="utf-8")
    tops, notes = load_etf_tops(p, TODAY, ["00981A", "00982A", "00985A"], CFG["max_age_days"])
    assert {t.etf for t in tops} == {"00981A", "00982A"} and tops[0].weights["2330"] == 0.095
    assert any("00982A" in n for n in notes) and any("00985A" in n for n in notes)
    assert not any("00981A" in n for n in notes)


def test_fix_active_share():
    w = portfolio()
    clone = EtfTop("00981A", TODAY, dict(our_top15(w)))
    ranked = [f"{1000 + i}" for i in range(1, 15)] + [f"{1200 + i}" for i in range(1, 20)]
    fixed, notes = fix_active_share(w, ranked, [clone], CFG)
    assert check_active_share(fixed, [clone], CFG["min"], CFG["min_diff_names"]) == []
    assert 1 <= len(notes) <= CFG["max_swaps"] and fixed["2330"] == 0.21
    assert sum(fixed.values()) == pytest.approx(sum(w.values()))


def test_fix_active_share_gives_up_without_raising():      # 換不出來時照樣回傳，由閘門判斷
    w = portfolio()
    clone = EtfTop("00981A", TODAY, dict(our_top15(w)))
    fixed, notes = fix_active_share(w, list(w), [clone], CFG)        # every candidate is already held
    assert fixed == w and notes and "Active Share" in notes[-1]
