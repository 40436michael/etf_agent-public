import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import agent.ingest.sbl as sb
from agent.config import load_strategy
from agent.features.factors import build_features, sbl_short_ratio
from agent.features.history import History
from agent.ingest.parsing import NoData
from agent.ingest.sbl import parse_tpex_sbl, parse_twse_twt93u, update_sbl_history
from agent.universe import load_universe

F = Path(__file__).parent / "fixtures" / "official"
D = date(2026, 10, 30)


def read(name: str) -> bytes:
    return (F / name).read_bytes()


def test_twse_short_sales_are_the_sbl_columns_sold_today():
    sold = parse_twse_twt93u(read("twt93u_20261030.json"), D)
    assert sold["2330"] == 533_000 and sold["2344"] == 2_089_000 and sold["3661"] == 59_000


def test_tpex_short_sales_are_the_same_column():
    sold = parse_tpex_sbl(read("tpex_sbl_20261030.json"), D)
    assert sold["5274"] == 21_000 and sold["8299"] == 166_000 and sold["006201"] == 0


@pytest.mark.parametrize("body", [b'{"stat":"OK","date":"20261102","data":[]}',
                                  b'{"stat":"\\u5f88\\u62b1\\u6b49","date":"20261102"}'])
def test_a_twse_day_without_rows_is_no_data(body):
    # 11/1: a day not yet published (or not traded) answers OK with no rows
    with pytest.raises(NoData):
        parse_twse_twt93u(body, date(2026, 11, 2))


def test_a_tpex_day_without_rows_is_no_data():
    with pytest.raises(NoData):
        parse_tpex_sbl(b'{"date":"20261102","tables":[{"date":"115/11/02","data":[]}]}', date(2026, 11, 2))


def test_a_table_of_another_day_is_no_data():
    with pytest.raises(NoData):
        parse_twse_twt93u(read("twt93u_20261030.json"), date(2026, 10, 29))
    with pytest.raises(NoData):
        parse_tpex_sbl(read("tpex_sbl_20261030.json"), date(2026, 10, 29))


DAYS = [date(2026, 10, 26) + timedelta(days=i) for i in range(5)]


def test_the_history_fetches_only_the_days_it_lacks_and_keeps_the_stock_list(tmp_path):
    asked = []

    def fetch(day, store):
        asked.append(day)
        if day == DAYS[2]:
            raise NoData("not published")
        return {"2330": 1000 * day.day, "9999": 5}, []

    path = tmp_path / "sbl_short.csv"
    frame, notes = update_sbl_history(path, DAYS, tmp_path, {"2330", "3661"}, fetch)
    assert asked == DAYS and list(frame.index) == [d for d in DAYS if d != DAYS[2]]
    assert list(frame.columns) == ["2330"] and frame.loc[DAYS[0], "2330"] == 26_000
    assert len(notes) == 1 and "10-28" in notes[0]
    asked.clear()
    frame, _ = update_sbl_history(path, DAYS, tmp_path, {"2330", "3661"}, fetch)
    assert asked == [DAYS[2]] and frame.loc[DAYS[4], "2330"] == 30_000      # read back from the file


def test_the_history_fetches_at_most_a_cap_of_days_per_run(tmp_path):
    asked = []
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(40)]
    update_sbl_history(tmp_path / "s.csv", days, tmp_path, {"2330"}, lambda d, s: (asked.append(d), ({"2330": 1}, []))[1],
                       max_fetch=25)
    assert asked == days[-25:]                     # the newest days first matter most for the window


def _frames(days, codes, volume=1_000_000, close=100.0):
    idx = pd.Index(days)
    c = pd.DataFrame(close, index=idx, columns=codes)
    return c, c * volume


def test_the_ratio_uses_the_window_before_the_as_of_day():
    """Research 2026-10-31: SBL short sales over 20 days ÷ the 20-day average volume, a day late as in the research."""
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(30)]
    close, value = _frames(days, ["A", "B"])
    sbl = pd.DataFrame({"A": 50_000.0, "B": 0.0}, index=pd.Index(days))
    sbl.loc[days[-1], "A"] = 9e9                   # the as-of day itself is never read
    r = sbl_short_ratio(sbl, close, value, days[-1], 20, 16)
    assert r["A"] == pytest.approx(20 * 50_000 / 1_000_000) and r["B"] == 0.0


def test_too_few_days_or_no_row_is_missing():
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(30)]
    close, value = _frames(days, ["A", "B"])
    sbl = pd.DataFrame({"A": 1.0}, index=pd.Index(days[-10:]))
    r = sbl_short_ratio(sbl, close, value, days[-1], 20, 16)
    assert r["A"] is None and r["B"] is None
    assert sbl_short_ratio(None, close, value, days[-1], 20, 16) == {}


def _features(sbl):
    U = load_universe()
    S = load_strategy()
    days = [date(2025, 10, 1) + timedelta(days=i) for i in range(300) if (date(2025, 10, 1) + timedelta(days=i)).weekday() < 5]
    rng = np.random.default_rng(4)
    px = pd.DataFrame({c: 100 * np.cumprod(1 + rng.normal(0, 0.02, len(days))) for c in U}, index=days)
    h = History(px, px, px * 2e6)
    taiex = pd.Series(20000 * np.cumprod(1 + rng.normal(0, 0.01, len(days))), index=days)
    return build_features(U, h, taiex, pd.DataFrame(), [], {}, [], [], 1e9, days[-1], S, set(), sbl=sbl), days


def test_heavy_short_selling_scores_low_with_its_weight_in_every_regime():
    """11/2 (the user's choice): 0.05 in every regime, from momentum in risk_on and neutral (they overlap most, rank
    correlation −0.37) and from foreign flows in risk_off, where momentum already weighs 0."""
    W = load_strategy()["factor_weights"]
    assert {r: W["sbl_short"][r] for r in ("risk_on", "neutral", "risk_off")} == dict.fromkeys(("risk_on", "neutral", "risk_off"), 0.05)
    assert (W["momentum_mid"]["risk_on"], W["momentum_mid"]["neutral"], W["flow_foreign"]["risk_off"]) == (0.20, 0.05, 0.15)
    feats0, days = _features(None)
    ai = sorted(c for c, s in load_universe().items() if s.is_ai)
    sbl = pd.DataFrame({c: float(i * 1000) for i, c in enumerate(ai)}, index=pd.Index(days[-25:]))
    feats, _ = _features(sbl)
    assert feats[ai[-1]].z["sbl_short"] < 0 < feats[ai[1]].z["sbl_short"]          # more short selling, lower z
    assert feats[ai[-1]].raw["sbl_short"] > feats[ai[1]].raw["sbl_short"]
    for c in (ai[1], ai[-1]):
        for r in ("risk_on", "neutral", "risk_off"):
            assert feats[c].scores[r] - feats0[c].scores[r] == pytest.approx(0.05 * feats[c].z["sbl_short"])
    assert "sbl_short" not in feats[ai[0]].missing


def test_fetch_sbl_day_joins_both_markets(monkeypatch, tmp_path):
    pages = {sb.TWT93U_URL.format(d=D): read("twt93u_20261030.json"), sb.TPEX_SBL_URL.format(d=D): read("tpex_sbl_20261030.json")}
    monkeypatch.setattr(sb, "http_get", lambda url, **kw: pages[url])
    sold, snaps = sb.fetch_sbl_day(D, tmp_path)
    assert sold["2330"] == 533_000 and sold["5274"] == 21_000
    assert [s.key for s in snaps] == ["twse.twt93u.20261030", "tpex.sbl.20261030"]


def _day(tmp_path, sbl):
    from agent.day import prepare_day
    from tests.world_helpers import NOW, fixture_fetchers, make_world, write_pack
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    f = fixture_fetchers(frame, taiex)
    f.sbl = sbl
    day = prepare_day(date(2026, 10, 27), paths, f, NOW)
    return day, json.loads((day.run_dir / "sbl.json").read_text(encoding="utf-8"))


def test_the_day_scores_short_sales_into_sbl_json_and_keeps_their_gaps_out_of_the_packet(tmp_path):
    asked = []

    def sbl(path, days, store, codes):
        asked.append(days)
        return (pd.DataFrame({c: float(i) for i, c in enumerate(sorted(codes))}, index=pd.Index(days)),
                ["借券賣出 10-21：NoData: not published"])

    day, doc = _day(tmp_path, sbl)
    assert len(asked[0]) == 20 and asked[0][-1] < day.asof               # the 20 trading days before the as-of day
    assert doc["stored_days"] == 20 and doc["notes"] == ["借券賣出 10-21：NoData: not published"]
    assert len(doc["ratio_and_z"]) > 50 and not any("借券" in n for n in day.notes)


def test_a_short_sale_fetch_that_fails_is_noted_in_sbl_json_only(tmp_path):
    def down(*a):
        raise RuntimeError("TWSE down")

    day, doc = _day(tmp_path, down)
    assert doc["stored_days"] == 0 and doc["ratio_and_z"] == {} and "TWSE down" in doc["notes"][0]
    assert not any("借券" in n for n in day.notes)
