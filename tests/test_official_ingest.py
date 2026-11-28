from datetime import date, datetime
from pathlib import Path

import pytest

from agent.ingest.exrights import parse_tpex_exright, parse_twse_twt49u
from agent.ingest.flows import InstFlow, parse_tpex_insti, parse_twse_t86
from agent.ingest.market import (build_market_day, parse_bfi82u_foreign, parse_fmtqik, parse_mi_index_breadth,
                                 parse_tpex_index, parse_tpex_pe, parse_twse_bwibbu)
from agent.ingest.parsing import NoData, tw_date
from agent.ingest.snapshots import save_snapshot
from agent.timeutil import TPE

F = Path(__file__).parent / "fixtures" / "official"
D = date(2026, 10, 22)


def read(name: str) -> bytes:
    return (F / name).read_bytes()


def test_tw_date_formats():
    assert tw_date("115年10月22日") == tw_date("115/10/22") == tw_date("1151022") == tw_date("20261022") == D


def test_twse_t86():
    f = parse_twse_t86(read("t86_20261022.json"), D)
    assert f["2330"] == InstFlow("2330", D, -12_694_626, 1_349_951)


def test_tpex_insti():
    f = parse_tpex_insti(read("tpex_insti_20261022.json"), D)
    assert f["5274"] == InstFlow("5274", D, -5_568, -7_900) and f["3529"].foreign_net_shares == 230_886


def test_market_parts():
    assert parse_fmtqik(read("fmtqik_202610.json"))[D] == (46041.43, -846.34)
    assert parse_mi_index_breadth(read("mi_index_ms_20261022.json")) == (247, 756)
    assert parse_bfi82u_foreign(read("bfi82u_20261022.json")) == -81_582_101_452.0
    assert parse_tpex_index(read("tpex_index.json"))[D] == 381.69


def test_build_market_day():
    m = build_market_day(D, read("fmtqik_202610.json"), read("mi_index_ms_20261022.json"),
                         read("bfi82u_20261022.json"), read("tpex_index.json"))
    assert (m.taiex_close, m.up_count, m.down_count, m.otc_close) == (46041.43, 247, 756, 381.69)
    assert m.taiex_chg_pct == pytest.approx(-846.34 / 46887.77)


def _market_pages(tpex_index: bytes):
    return lambda url, **kw: (read("fmtqik_202610.json") if "FMTQIK" in url else
                              read("mi_index_ms_20261022.json") if "MI_INDEX" in url else
                              read("bfi82u_20261022.json") if "BFI82U" in url else tpex_index)


def test_an_empty_tpex_index_falls_back_to_cnyes(monkeypatch, tmp_path):
    # 11/1 evening the TPEx OpenAPI file was `[]` while cnyes OTC01 had the day's close
    import agent.ingest.market as mk
    asked = []

    def cnyes(symbol, start, end, store):
        asked.append((symbol, end))
        return {D: 381.69}, save_snapshot(store, "vendor.cnyes.TWS_OTC01_INDEX", "https://ws.api.cnyes.com/x", "vendor",
                                          datetime(2026, 10, 22, 14, 30, tzinfo=TPE), b"{}")

    monkeypatch.setattr(mk, "http_get", _market_pages(b"[]"))
    monkeypatch.setattr(mk, "fetch_cnyes_history", cnyes)
    m, snaps = mk.fetch_market_day(D, tmp_path)
    assert m.otc_close == 381.69 and asked == [("TWS:OTC01:INDEX", D)]
    assert "vendor.cnyes.TWS_OTC01_INDEX" in [s.key for s in snaps]


def test_the_tpex_index_is_used_when_it_has_the_day(monkeypatch, tmp_path):
    import agent.ingest.market as mk
    monkeypatch.setattr(mk, "http_get", _market_pages(read("tpex_index.json")))
    monkeypatch.setattr(mk, "fetch_cnyes_history", lambda *a, **k: pytest.fail("cnyes should not be asked"))
    assert mk.fetch_market_day(D, tmp_path)[0].otc_close == 381.69


def test_both_otc_sources_failing_leave_the_close_missing(monkeypatch, tmp_path):
    import agent.ingest.market as mk

    def down(*a, **k):
        raise RuntimeError("cnyes down")

    monkeypatch.setattr(mk, "http_get", _market_pages(b"[]"))
    monkeypatch.setattr(mk, "fetch_cnyes_history", down)
    assert mk.fetch_market_day(D, tmp_path)[0].otc_close is None


def test_pe():
    twse = parse_twse_bwibbu(read("bwibbu_20261022.json"))
    assert twse["2330"] == 27.65 and twse["6669"] == 5.9
    assert parse_tpex_pe(read("tpex_pe_20261022.json"))["5274"] == 106.8


def test_ex_rights():
    ex = {(e.code, e.ex_date): e for e in parse_twse_twt49u(read("twt49u_sample.json"))}
    e = ex[("2330", date(2026, 9, 16))]
    assert e.cash_dividend == pytest.approx(7.000001) and e.stock_ratio == 0
    e = ex[("6658", date(2025, 1, 6))]
    assert e.cash_dividend == 0 and e.stock_ratio == pytest.approx(76.80 / 75.66 - 1)
    t = {e.code: e for e in parse_tpex_exright(read("tpex_exright_daily.json"))}
    assert t["3691"].ex_date == date(2026, 10, 27) and t["3691"].stock_ratio == pytest.approx(109 / 106.15 - 1)
    assert t["00888"].cash_dividend == 1.5 and t["00888"].stock_ratio == pytest.approx(0, abs=1e-9)


def test_no_data_raises():
    with pytest.raises(NoData):
        parse_twse_t86('{"stat": "很抱歉，沒有符合條件的資料!"}'.encode(), D)
