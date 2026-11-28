import json
from datetime import date, datetime

import agent.ingest.halts as hm
from agent.features.facts import market_facts
from agent.ingest.halts import fetch_halts, parse_tpex_halts, parse_twse_halts
from agent.ingest.intl import TRIGGER_SYMBOLS, IntlQuote, intl_quote_from_chart
from agent.ingest.market import MarketDay
from agent.ingest.yahoo import YahooSeries

T = date(2026, 10, 27)
TWSE = [{"Code": "1218", "TradingHaltDate": "1151027", "TradingResumptionDate": "1151029"},
        {"Code": "2330", "TradingHaltDate": "1151020", "TradingResumptionDate": "1151023"},
        {"Code": "3661", "TradingHaltDate": "1151026", "TradingResumptionDate": ""}]
TPEX = [{"Date": "1151026", "SecuritiesCompanyCode": "8299", "SuspensionOfTrading": "Ｙ"},
        {"Date": "1151026", "SecuritiesCompanyCode": "3105", "SuspensionOfTrading": ""}]


def test_twse_halts_cover_the_trade_date_until_resumption():
    assert parse_twse_halts(TWSE, T) == {"1218", "3661"}


def test_tpex_suspensions():
    assert parse_tpex_halts(TPEX) == {"8299"}


def test_fetch_joins_both_markets(tmp_path, monkeypatch):
    pages = {hm.TWSE_URL: json.dumps(TWSE).encode(), hm.TPEX_URL: json.dumps(TPEX).encode()}
    monkeypatch.setattr(hm, "http_get", lambda url, **kw: pages[url])
    halted, snaps = fetch_halts(T, tmp_path)
    assert halted == {"1218", "3661", "8299"} and [s.key for s in snaps] == ["twse.twtawu", "tpex.cmode"]


def _day2(tmp_path, halted_fn):
    from agent.day import prepare_day
    from tests.world_helpers import NOW, fixture_fetchers, run_day1, write_day2_pack
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    fetchers = fixture_fetchers(frame, taiex)
    probe = prepare_day(date(2026, 10, 28), paths, fetchers, NOW)
    held = sorted(probe.dp.tradable_shares)[0]
    base = probe.baselines[probe.regime.suggested]
    candidate = next(c for c in sorted(base.weights, key=lambda c: -base.weights[c]) if c not in probe.dp.tradable_shares)
    fetchers.halts = lambda day, store: (halted_fn(held, candidate), [])
    return prepare_day(date(2026, 10, 28), paths, fetchers, NOW), held, candidate


def test_a_halted_holding_is_kept_and_a_halted_name_is_not_bought(tmp_path):
    from agent.day import program_version
    day, held, candidate = _day2(tmp_path, lambda h, c: {h, c})
    v = program_version(day)
    assert v.status == "ok", v.issues
    assert v.target_shares.get(held, 0) == day.dp.tradable_shares[held] and candidate not in v.target_shares
    assert any("停止交易" in title and held in msg for title, msg, _ in day.alerts)


def test_the_gate_rejects_any_order_in_a_halted_name(tmp_path):
    from agent.day import gate_context
    from agent.risk.gate import run_gate
    day, held, _ = _day2(tmp_path, lambda h, c: {h})
    base = day.baselines[day.regime.suggested]
    target = dict(day.dp.tradable_shares) | {held: 0}
    codes = {e.code for e in run_gate(gate_context(day, day.regime.suggested, None, base.compliance), target)}
    assert "E_HALTED" in codes


def _q(sym, chg, close=100.0, day=date(2026, 10, 27)):
    return IntlQuote(sym, day, close, close / (1 + chg), chg)


def test_leaders_korea_and_risk_become_market_facts():
    m = MarketDay(date(2026, 10, 27), 46000.0, 0.01, 600, 300, 1e10, 380.0)
    intl = {"NVDA": _q("NVDA", 0.05), "MU": _q("MU", -0.031), "005930.KS": _q("005930.KS", 0.02),
            "000660.KS": _q("000660.KS", 0.04), "^VIX": _q("^VIX", 0.40, close=25.0), "NQ=F": _q("NQ=F", 0.004)}
    src = {"taiex": "a", "breadth": "b", "foreign": "c", "otc": "d", "intl": "vendor.yahoo_intl", "futures": "f"}
    facts = market_facts(m, intl, None, src)
    assert "輝達 +5.00%" in facts["mkt.us_ai"].statement and "美光 -3.10%" in facts["mkt.us_ai"].statement
    assert "SK 海力士 +4.00%" in facts["mkt.korea"].statement
    assert "VIX 25.00（+40.0%）" in facts["mkt.risk"].statement
    assert facts["mkt.risk"].source_keys == ("vendor.yahoo_intl.VIX", "vendor.yahoo_intl.NQ_F")
    assert facts["mkt.korea"].source_keys == ("vendor.yahoo_intl.005930.KS", "vendor.yahoo_intl.000660.KS")


def test_each_overseas_quote_is_its_own_source():
    """S5 was one ^SOX link standing for every Yahoo quote: a reviewer following it found only the SOX."""
    from agent.features.facts import source_key, source_name
    assert source_key("vendor.yahoo_intl.SOX") == "vendor.yahoo_intl.SOX"
    assert source_key("vendor.yahoo_intl.SOX.history") == "vendor.yahoo_intl.SOX"
    assert source_key("vendor.yahoo_intl.005930.KS") == "vendor.yahoo_intl.005930.KS"
    assert source_name("vendor.yahoo_intl.SOX") == "Yahoo Finance 費城半導體指數"
    assert source_name("vendor.yahoo_intl.000660.KS") == "Yahoo Finance SK 海力士"
    assert source_name("twse.t86") == "證交所三大法人買賣超（T86）"


def _series(sym, *closes):
    days = [date(2026, 10, 26), date(2026, 10, 27)]
    return YahooSeries(sym, days, list(closes), list(closes), [0, 0])


def test_the_sanity_bound_depends_on_what_is_quoted():
    assert intl_quote_from_chart(_series("^VIX", 18.0, 26.0), "^VIX") is not None           # fear spikes are real
    assert intl_quote_from_chart(_series("SMCI", 40.0, 52.0), "SMCI") is not None           # earnings gaps are real
    assert intl_quote_from_chart(_series("^SOX", 5000.0, 6000.0), "^SOX") is None           # an index does not do +20%


def test_the_morning_wait_asks_only_for_the_trigger_symbols(tmp_path):
    import agent.run_daily as rd
    from tests.world_helpers import FakeFlowPortal, fixture_fetchers, run_day1, write_day2_pack, NOW
    from tests.llm_helpers import FakeRunner, err
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, llm=False)
    asked = []
    fetchers = fixture_fetchers(frame, taiex)
    fetchers.intl = lambda symbols, store, today: asked.append(tuple(symbols)) or ({"^SOX": _q("^SOX", 0.0)}, [])
    rd.run_final(date(2026, 10, 28), paths, fetchers, datetime(2026, 10, 28, 5, 40, tzinfo=NOW.tzinfo),
                 portal=FakeFlowPortal(trading_day="2026-10-28"), runner=FakeRunner([err("rate_limit")]),
                 sleep_fn=lambda s: None, llm=True)
    assert asked and asked[0] == TRIGGER_SYMBOLS
