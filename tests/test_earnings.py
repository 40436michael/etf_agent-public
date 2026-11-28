import math
import statistics
from datetime import date

import agent.ingest.earnings as em
from agent.config import load_strategy
from agent.features.factors import factor_weights_for
from agent.ingest.earnings import eps_sue, parse_ytd_eps, refresh_eps, single_quarter

PAGE = """<html><body>
<table><tr><td>註1：依證券交易法第36條規定</td></tr></table>
<table><tr><th>公司代號</th><th>公司名稱</th><th>營業收入</th><th>基本每股盈餘（元）</th></tr>
<tr><td>2330</td><td>台積電</td><td>1,773,045,533</td><td>29.31</td></tr>
<tr><td>3105</td><td>穩懋</td><td>8,000,000</td><td>-0.52</td></tr></table>
<table><tr><th>公司代號</th><th>公司名稱</th><th>利息淨收益</th><th>手續費淨收益</th><th>基本每股盈餘（元）</th></tr>
<tr><td>2881</td><td>富邦金</td><td>1</td><td>2</td><td>6.67</td></tr>
<tr><td>2882</td><td>國泰金</td><td>1</td><td>2</td><td>--</td></tr></table>
</body></html>""".encode("utf-8")


def test_parse_reads_eps_wherever_each_table_puts_it():
    assert parse_ytd_eps(PAGE) == {"2330": 29.31, "3105": -0.52, "2881": 6.67}


def test_single_quarters_from_year_to_date():
    ytd = {(2025, 1): {"A": 1.0, "B": 2.0}, (2025, 2): {"A": 2.5}, (2025, 3): {"A": 4.5, "B": 5.0}}
    q = single_quarter(ytd)
    assert q[(2025, 1)] == {"A": 1.0, "B": 2.0} and q[(2025, 2)] == {"A": 1.5} and q[(2025, 3)] == {"A": 2.0}


def _quarters(values: list[float]) -> dict:
    """Single-quarter EPS of one company "A", oldest first, ending at 2026 Q3."""
    keys, y, q = [], 2026, 3
    for _ in values:
        keys.append((y, q))
        y, q = (y, q - 1) if q > 1 else (y - 1, 4)
    return {k: {"A": v} for k, v in zip(reversed(keys), values)}


def test_sue_is_this_years_change_over_the_spread_of_past_changes():
    eps = [1.0, 1.1, 1.2, 1.0, 1.3, 1.2, 1.5, 1.1, 1.6, 1.4, 1.7, 1.5, 2.4]     # 13 quarters, 2023 Q3 … 2026 Q3
    past = [eps[i] - eps[i - 4] for i in range(4, 12)]
    got = eps_sue(_quarters(eps), (2026, 3), history=8, min_history=4)["A"]
    assert math.isclose(got, (2.4 - 1.6) / statistics.stdev(past))


def test_too_little_history_or_no_report_gives_no_sue():
    assert eps_sue(_quarters([1.0, 1.1, 1.2, 1.0, 1.3, 1.2]), (2026, 3), history=8, min_history=4)["A"] is None
    assert eps_sue({(2025, 3): {"A": 1.0}}, (2026, 3), history=8, min_history=4) == {}


def test_history_is_fetched_once_and_only_the_current_season_again(tmp_path, monkeypatch):
    calls = []

    def fetch(year, season, store):
        calls.append((year, season))
        return {"A": float(season)}, []

    monkeypatch.setattr(em, "fetch_ytd_eps", fetch)
    path = tmp_path / "eps_ytd.csv"
    refresh_eps(path, (2026, 3), history=8, store=tmp_path)
    first = list(calls)
    assert first[0] == (2023, 2) and first[-1] == (2026, 3) and len(first) == 14
    calls.clear()
    refresh_eps(path, (2026, 3), history=8, store=tmp_path)
    assert calls == [(2026, 3)]


S = load_strategy()


def test_the_weight_moves_only_in_the_window_and_once_enough_have_reported():
    es = S["earnings_surprise"]
    inside, outside = date(2026, 11, 5), date(2026, 10, 30)
    w = factor_weights_for(S, inside, reported=es["min_reported"])
    assert w["earnings_surprise"]["neutral"] == es["weight"]
    assert math.isclose(w["revenue"]["neutral"], S["factor_weights"]["revenue"]["neutral"] - es["weight"])
    assert factor_weights_for(S, outside, reported=50)["earnings_surprise"] == {"risk_on": 0, "neutral": 0, "risk_off": 0}
    assert factor_weights_for(S, inside, reported=es["min_reported"] - 1)["revenue"] == S["factor_weights"]["revenue"]


def test_prepare_day_asks_for_eps_only_in_the_earnings_season(tmp_path, monkeypatch):
    import copy

    import agent.day as day_mod
    from agent.day import prepare_day
    from tests.world_helpers import NOW, fixture_fetchers, make_world, write_pack
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    calls = []
    fetchers = fixture_fetchers(frame, taiex)
    fetchers.eps = lambda path, quarter, history, min_history, store: calls.append(list(quarter)) or {}
    prepare_day(date(2026, 10, 27), paths, fetchers, NOW)                    # as-of 10/22: before the season
    assert calls == []
    season = copy.deepcopy(S)
    season["earnings_surprise"]["from"] = date(2026, 10, 1)
    monkeypatch.setattr(day_mod, "load_strategy", lambda: copy.deepcopy(season))
    prepare_day(date(2026, 10, 27), paths, fetchers, NOW)
    assert calls == [[2026, 3]]
