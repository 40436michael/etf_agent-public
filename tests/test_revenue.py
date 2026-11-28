from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import agent.ingest.revenue as rev
from agent.ingest.revenue import MonthRevenue, latest_available_month, parse_mops_revenue_html, update_revenue_panel

F = Path(__file__).parent / "fixtures" / "revenue"


def test_latest_available_month():
    assert latest_available_month(date(2026, 10, 26)) == (2026, 9)
    assert latest_available_month(date(2026, 11, 10)) == (2026, 9)
    assert latest_available_month(date(2026, 11, 11)) == (2026, 10)
    assert latest_available_month(date(2027, 1, 5)) == (2026, 11)


def test_parse_fixture():
    sii = parse_mops_revenue_html((F / "sii_0_115_9.html").read_bytes(), 2026, 9)
    assert sii["2330"] == MonthRevenue("2330", 2026, 9, 511_857_399.0)
    assert sii["2881"].revenue == 19_467_727.0                     # 金融股照樣解析
    assert parse_mops_revenue_html((F / "sii_1_115_9.html").read_bytes(), 2026, 9)["3661"].revenue == 9_978_701.0
    assert parse_mops_revenue_html((F / "otc_0_115_9.html").read_bytes(), 2026, 9)["5274"].revenue == 1_636_326.0
    assert parse_mops_revenue_html((F / "otc_1_115_9.html").read_bytes(), 2026, 9)["4966"].revenue == 1_503_134.0


def test_update_panel_fetches_only_missing_months(tmp_path, monkeypatch):
    calls = []

    def fake_fetch(year, month, store):
        calls.append((year, month))
        return {"2330": MonthRevenue("2330", year, month, float(year * 100 + month))}, []

    monkeypatch.setattr(rev, "fetch_month_revenue", fake_fetch)
    path = tmp_path / "revenue.csv"
    p = update_revenue_panel(path, date(2026, 10, 26), 3, tmp_path)
    assert calls == [(2026, 7), (2026, 8), (2026, 9)] and p.loc[(2026, 9), "2330"] == 202609.0
    calls.clear()
    p = update_revenue_panel(path, date(2026, 11, 11), 3, tmp_path)
    assert calls == [(2026, 10)] and list(p.index)[-1] == (2026, 10) and isinstance(p, pd.DataFrame)


def test_during_the_filing_days_last_month_is_refetched_each_run_but_never_stored(tmp_path, monkeypatch):
    calls, filed = [], {"2330"}

    def fake_fetch(year, month, store):
        calls.append((year, month))
        codes = filed if (year, month) == (2026, 10) else {"2330", "2317"}
        return {c: MonthRevenue(c, year, month, float(year * 100 + month)) for c in codes}, []

    monkeypatch.setattr(rev, "fetch_month_revenue", fake_fetch)
    path = tmp_path / "revenue.csv"
    update_revenue_panel(path, date(2026, 10, 26), 3, tmp_path)
    calls.clear()
    p = update_revenue_panel(path, date(2026, 11, 3), 3, tmp_path)
    assert calls == [(2026, 10)]                                     # only the page being filled in
    assert p.loc[(2026, 10), "2330"] == 202610.0 and pd.isna(p.loc[(2026, 10), "2317"])
    assert "2026-10" not in path.read_text(encoding="utf-8")         # a partial month never reaches the file
    filed.add("2317")
    calls.clear()
    p = update_revenue_panel(path, date(2026, 11, 4), 3, tmp_path)
    assert calls == [(2026, 10)] and p.loc[(2026, 10), "2317"] == 202610.0
    calls.clear()
    update_revenue_panel(path, date(2026, 11, 11), 3, tmp_path)
    assert calls == [(2026, 10)] and "2026-10" in path.read_text(encoding="utf-8")   # stored once the 10th has passed
    calls.clear()
    update_revenue_panel(path, date(2026, 11, 12), 3, tmp_path)
    assert calls == []


def test_a_failed_refetch_during_the_filing_days_leaves_the_complete_months_stored(tmp_path, monkeypatch):
    def fake_fetch(year, month, store):
        if (year, month) == (2026, 10):
            raise RuntimeError("MOPS down (fixture)")
        return {"2330": MonthRevenue("2330", year, month, float(year * 100 + month))}, []

    monkeypatch.setattr(rev, "fetch_month_revenue", fake_fetch)
    path = tmp_path / "revenue.csv"
    with pytest.raises(RuntimeError):            # the run falls back to the stored file and says so (agent.day)
        update_revenue_panel(path, date(2026, 11, 3), 3, tmp_path)
    assert [x.split(",")[0] for x in path.read_text(encoding="utf-8").splitlines()[1:]] == ["2026-07", "2026-08", "2026-09"]
