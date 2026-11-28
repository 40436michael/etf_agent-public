import json
from datetime import date
from pathlib import Path

import pytest

import agent.ingest.quotes as qm
from agent.ingest.quotes import StaleData, fetch_daily_quotes, parse_tpex_web, parse_twse_web

FIX = Path(__file__).parent / "fixtures" / "quotes"
D = date(2026, 10, 22)
LATER = date(2026, 10, 27)
TWSE_WEB = {"stat": "OK", "date": "20261027", "tables": [
    {"title": "價格指數", "fields": ["指數", "收盤指數"], "data": [["發行量加權股價指數", "46,041.43"]]},
    {"title": "每日收盤行情", "fields": ["證券代號", "證券名稱", "成交股數", "成交筆數", "成交金額", "開盤價", "最高價",
                                     "最低價", "收盤價", "漲跌(+/-)", "漲跌價差"],
     "data": [["2330", "台積電", "29,796,590", "291,228", "71,536,783,195", "2,435.00", "2,435.00", "2,385.00",
               "2,385.00", "<p style= color:green>-</p>", "35.00"],
              ["2317", "鴻海", "1,000", "10", "245,000", "244.50", "250.50", "244.50", "245.00",
               "<p style= color:red>+</p>", "1.50"],
              ["1101", "台泥", "0", "0", "0", "--", "--", "--", "--", " ", "0.00"]]}]}
TPEX_WEB = {"date": "20261027", "stat": "ok", "tables": [
    {"title": "上櫃股票行情", "fields": ["代號", "名稱", "收盤", "漲跌", "開盤", "最高", "最低", "均價", "成交股數",
                                    "成交金額(元)"],
     "data": [["3105", "穩懋", "486.00", "-26.00 ", "517.00", "526.00", "482.00", "502.73", "24,584,270",
               "12,359,346,075"]]}]}


def _b(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode()


def test_parse_twse_web():
    q = parse_twse_web(_b(TWSE_WEB), LATER)
    assert q["2330"].close == 2385.0 and q["2330"].change == -35.0 and q["2330"].volume == 29796590
    assert q["2330"].value == 71536783195.0 and q["2317"].change == 1.5 and q["1101"].close is None


def test_parse_tpex_web():
    q = parse_tpex_web(_b(TPEX_WEB), LATER)
    assert q["3105"].close == 486.0 and q["3105"].change == -26.0 and q["3105"].value == 12359346075.0


def test_a_web_page_for_another_day_is_stale():
    with pytest.raises(StaleData):
        parse_twse_web(_b(TWSE_WEB | {"date": "20261022"}), LATER)
    with pytest.raises(StaleData):
        parse_tpex_web(_b(TPEX_WEB | {"date": "20261022"}), LATER)


def _openapi_pages() -> dict:
    return {qm.TWSE_URL: (FIX / "twse_stock_day_all.json").read_bytes(),
            qm.TPEX_URL: (FIX / "tpex_daily_close.json").read_bytes()}


def test_stale_openapi_falls_back_to_the_exchange_websites(tmp_path, monkeypatch):
    pages = _openapi_pages() | {qm.twse_web_url(LATER): _b(TWSE_WEB), qm.tpex_web_url(LATER): _b(TPEX_WEB)}
    monkeypatch.setattr(qm, "http_get", lambda url, **kw: pages[url])
    quotes, snaps = fetch_daily_quotes(LATER, tmp_path)
    assert quotes["2330"].close == 2385.0 and quotes["3105"].close == 486.0 and quotes["2330"].day == LATER
    assert [(s.key, s.url) for s in snaps] == [("twse.stock_day_all", qm.twse_web_url(LATER)),
                                               ("tpex.daily_close", qm.tpex_web_url(LATER))]


def test_fresh_openapi_never_asks_the_websites(tmp_path, monkeypatch):
    pages = _openapi_pages()
    monkeypatch.setattr(qm, "http_get", lambda url, **kw: pages[url])
    _, snaps = fetch_daily_quotes(D, tmp_path)
    assert [s.url for s in snaps] == [qm.TWSE_URL, qm.TPEX_URL]


def test_still_stale_everywhere_raises_so_the_evening_run_retries(tmp_path, monkeypatch):
    pages = _openapi_pages() | {qm.twse_web_url(LATER): _b(TWSE_WEB | {"date": "20261022"}),
                                qm.tpex_web_url(LATER): _b(TPEX_WEB)}
    monkeypatch.setattr(qm, "http_get", lambda url, **kw: pages[url])
    with pytest.raises(StaleData):
        fetch_daily_quotes(LATER, tmp_path)
