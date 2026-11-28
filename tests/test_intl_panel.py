from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from agent.features.market_panel import PANEL_COLUMNS, append_market_day
from agent.ingest.intl import IntlQuote, expected_us_session, intl_quote_from_chart, us_data_ready
from agent.ingest.market import MarketDay
from agent.ingest.taifex import parse_txf_csv
from agent.ingest.yahoo import parse_yahoo_chart

F = Path(__file__).parent / "fixtures" / "intl"


def test_expected_us_session():
    h = [date(2026, 11, 26)]
    assert expected_us_session(date(2026, 10, 27), h) == date(2026, 10, 26)
    assert expected_us_session(date(2026, 11, 2), h) == date(2026, 10, 30)
    assert expected_us_session(date(2026, 11, 27), h) == date(2026, 11, 25)   # 感恩節


def test_intl_quote_from_chart():
    q = intl_quote_from_chart(parse_yahoo_chart((F / "yahoo_SOX.json").read_bytes()), "^SOX")
    assert q.day == date(2026, 10, 22) and q.close == pytest.approx(10731.98, abs=0.01)
    assert q.chg_pct == pytest.approx(10731.98046875 / 11505.5595703125 - 1)


def test_us_data_ready():
    q = {"^SOX": IntlQuote("^SOX", date(2026, 10, 22), 10731.98, 11505.56, -0.0672)}
    assert us_data_ready(q, date(2026, 10, 22)) and not us_data_ready(q, date(2026, 10, 23))
    assert not us_data_ready({}, date(2026, 10, 22))


def test_parse_txf_night_session():
    # 期交所把盤後時段算在下一個交易日：10/22 的盤後列是 10/21 15:00 到 10/22 05:00
    f = parse_txf_csv((F / "taifex_fut.csv").read_bytes(), date(2026, 10, 22))
    assert f.night_close == 47482.0 and f.day_close == 47482.0 - 469
    assert f.gap_pct == pytest.approx(469 / (47482 - 469))
    assert parse_txf_csv((F / "taifex_fut.csv").read_bytes(), date(2026, 10, 27)) is None


def test_parse_txf_json():          # 10/23 起 OpenAPI 改回英文欄位的 JSON，內容相同
    f = parse_txf_csv((F / "taifex_fut.json").read_bytes(), date(2026, 10, 22))
    assert f.night_close == 47482.0 and f.day_close == 47482.0 - 469
    assert parse_txf_csv((F / "taifex_fut.json").read_bytes(), date(2026, 10, 27)) is None


def test_append_market_day():
    panel = pd.DataFrame([{c: 1.0 for c in PANEL_COLUMNS}], index=[date(2026, 10, 21)])
    m = MarketDay(date(2026, 10, 22), 46041.43, -0.018, 247, 756, -81_582_101_452.0, 381.69)
    sox = IntlQuote("^SOX", date(2026, 10, 22), 10731.98, 11505.56, -0.0672)
    out = append_market_day(panel, m, sox, None)
    row = out.loc[date(2026, 10, 22)]
    assert row["TAIEX"] == 46041.43 and row["OTC"] == 381.69 and row["SOX"] == 10731.98
    assert row["UP_RATIO"] == pytest.approx(247 / 1003) and pd.isna(row["TWD"])


def test_a_yahoo_snapshot_is_dated_by_its_last_trade_not_the_fetch_day(tmp_path, monkeypatch):
    """10/27 05:30 the morning version said its US quotes were "as of" 14:30 that afternoon: the stamp was the query's
    end date at 14:30. The US close behind them was 04:00 that morning."""
    import json
    from datetime import date, datetime
    import agent.ingest.yahoo as yahoo
    from agent.timeutil import TPE

    us_close = datetime(2026, 10, 27, 4, 0, tzinfo=TPE)
    body = {"chart": {"result": [{"meta": {"symbol": "^SOX", "regularMarketTime": int(us_close.timestamp())},
                                  "timestamp": [int(datetime(2026, 10, 23, 21, 30, tzinfo=TPE).timestamp()),
                                                int(datetime(2026, 10, 26, 21, 30, tzinfo=TPE).timestamp())],
                                  "indicators": {"quote": [{"close": [100.0, 102.82], "volume": [0, 0]}]}}]}}
    monkeypatch.setattr(yahoo, "http_get", lambda url, **kw: json.dumps(body).encode())
    monkeypatch.setattr("agent.ingest.snapshots.now_tpe", lambda: datetime(2026, 10, 27, 5, 30, 48, tzinfo=TPE))
    _, snap = yahoo.fetch_yahoo_chart("^SOX", date(2026, 10, 13), date(2026, 10, 27), tmp_path)
    assert snap.content_as_of == us_close
    assert snap.content_as_of <= snap.fetched_at


def test_the_us_week_keeps_two_weeks_per_symbol_and_skips_a_failure(tmp_path, monkeypatch):
    import agent.ingest.intl as intl
    from agent.ingest.yahoo import YahooSeries
    asked = []

    def chart(sym, start, end, store, key=None):
        asked.append((sym, key))
        if sym == "^IXIC":
            raise RuntimeError("down (fixture)")
        return YahooSeries(sym, [start, end], [1.0, 2.0], [1.0, 2.0], [0, 0]), None

    monkeypatch.setattr(intl, "fetch_yahoo_chart", chart)
    got = intl.fetch_us_week(("^SOX", "^IXIC"), tmp_path, date(2026, 11, 7))
    assert list(got) == ["^SOX"] and got["^SOX"].dates == [date(2026, 10, 24), date(2026, 11, 7)]
    assert asked == [("^SOX", "vendor.yahoo_intl.SOX"), ("^IXIC", "vendor.yahoo_intl.IXIC")]
