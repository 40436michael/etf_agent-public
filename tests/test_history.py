from datetime import date

import pandas as pd
import pytest

from agent.features.history import History, adjust_factor, append_official_day, flag_anomalies, splice_predecessor
from agent.ingest.exrights import ExRight
from agent.ingest.quotes import DailyQuote

D1, D2 = date(2026, 10, 21), date(2026, 10, 22)


def tiny_history(adj: list[float], close: list[float], code: str = "2330") -> History:
    idx = [date(2026, 10, 21 - len(adj) + 1 + i) for i in range(len(adj))]
    return History(pd.DataFrame({code: adj}, index=idx), pd.DataFrame({code: close}, index=idx),
                   pd.DataFrame({code: [1e9] * len(adj)}, index=idx))


def quote(code: str = "2330", close: float = 100.0, day: date = D2) -> DailyQuote:
    return DailyQuote(code, day, close, 1000, close * 1000, None)


def test_adjust_factor():
    assert adjust_factor(100, 5, 0) == pytest.approx(0.95)
    assert adjust_factor(100, 0, 0.1) == pytest.approx(1 / 1.1)
    assert adjust_factor(100, 2, 0.05) == pytest.approx(98 / 1.05 / 100)


def test_append_on_ex_dividend_day():
    h = tiny_history(adj=[50.0], close=[100.0])            # 前一天：還原價 50、收盤 100
    notes = append_official_day(h, D2, {"2330": quote(close=96.0)}, [ExRight("2330", D2, 5.0, 0.0)])
    assert h.adj_close.loc[D2, "2330"] == pytest.approx(50 * 96 / 95)
    assert h.close.loc[D2, "2330"] == 96.0 and notes == []


def test_anomaly_flagged():
    h = tiny_history(adj=[100.0], close=[100.0])
    notes = append_official_day(h, D2, {"2330": quote(close=115.0)}, [])
    assert any("2330" in n for n in notes) and any("2330" in n for n in flag_anomalies(h, D2))


def test_splice_predecessor():
    idx = [date(2026, 9, 1), date(2026, 9, 2), date(2026, 9, 3), date(2026, 9, 4)]
    nan = float("nan")
    frame = pd.DataFrame({"3718": [nan, nan, 52.0, 53.0], "5371": [50.0, 51.0, nan, nan]}, index=idx)
    h = History(frame.copy(), frame.copy(), frame.copy())
    splice_predecessor(h, "3718", "5371", date(2026, 9, 3))
    assert list(h.adj_close["3718"]) == [50.0, 51.0, 52.0, 53.0]


def test_history_roundtrip(tmp_path):
    h = tiny_history(adj=[1.0, 2.0], close=[3.0, 4.0])
    h.save(tmp_path)
    back = History.load(tmp_path)
    assert back.adj_close.loc[D1, "2330"] == 2.0 and list(back.close.index) == list(h.close.index)
