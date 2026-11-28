import re
from datetime import date

import pandas as pd

from agent.features.history import History
from agent.memory import contribution, memory_summary

DAYS7 = ["2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03", "2026-11-04"]


def rec(day: str, base: dict, final: dict, version: str = "llm", aum: float = 1e9) -> dict:
    return {"trade_date": day, "asof": day, "mode": "prelim", "status": "ok", "regime_used": "neutral", "version": version,
            "baseline_weights": base, "final_weights": final, "est_cash": 0.035, "aum": aum,
            "llm": {"overrides": 2 if version == "llm" else None, "gate_codes": ["E_TILT"] if day == DAYS7[-1] else []}}


def history(prices: dict[str, list[float]], days: list[str]) -> History:
    idx = [date.fromisoformat(d) for d in days]
    close = pd.DataFrame(prices, index=idx, dtype=float)
    return History(close.copy(), close.copy(), close * 1e6)


def test_contribution_over_two_days():
    j = [rec("2026-10-27", base={"A": 0.5}, final={"A": 0.4, "B": 0.4}), rec("2026-10-28", base={"A": 0.5}, final={"A": 0.5})]
    h = history({"A": [100, 110], "B": [100, 90]}, ["2026-10-27", "2026-10-28"])
    c = contribution(j, h)
    assert abs(c["baseline"] - 0.05) < 1e-9 and abs(c["final"] - 0.0) < 1e-9 and c["days"] == 1


SEVEN_DAYS = [rec(d, {"A": 0.5}, {"A": 0.6}, "llm" if i % 2 else "program", 1e9 * (1 + 0.01 * i)) for i, d in enumerate(DAYS7)]
HIST = history({"A": [100 + i for i in range(7)]}, DAYS7)
PANEL = pd.DataFrame({"TAIEX": [20000 + 50 * i for i in range(7)]}, index=[date.fromisoformat(d) for d in DAYS7])


def test_summary_is_short_ordered_and_stable():
    s = memory_summary(SEVEN_DAYS, HIST, PANEL)
    assert len(s) <= 1500 and s.index("10-30") < s.index("11-02") and "10-27" not in s     # 只留最近 5 筆
    assert not re.search(r"T\d\d:\d\d", s) and s == memory_summary(SEVEN_DAYS, HIST, PANEL)
