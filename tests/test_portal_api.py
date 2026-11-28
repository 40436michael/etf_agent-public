import json
from datetime import date
from pathlib import Path

import pytest

from agent.ingest.datapack import load_datapack
from agent.portal.api import (download_datapack, orders_diff, parse_orders, parse_status, parse_trades, portal_trades,
                              submitted_orders)
from tests.portal_fake import BASE

FIX = Path(__file__).parent / "fixtures" / "portal"
DATAPACK_FIX = Path(__file__).parent / "fixtures" / "datapack"


def _listed() -> dict:
    """`/api/portfolio/orders/` on 10/26 evening, after the LLM version for 10/27 went in."""
    return json.loads((FIX / "orders_20261026.json").read_text(encoding="utf-8"))


def _dplan(orders) -> dict:
    return {"trade_date": "2026-10-27", "orders": [{"ticker": c, "side": s, "shares": n} for c, s, n in orders]}


def test_parse_status_during_rehearsal():
    s = parse_status(json.loads((FIX / "today_20261023.json").read_text(encoding="utf-8")))
    assert not s.window_open and s.window_state == "non_trading_day" and s.trading_day is None
    assert s.rehearsal_open and s.rehearsal_day == date(2026, 10, 27)
    assert s.dplan_status == "missing" and s.attempts_remaining == 25 and s.prospectus_status == "missing"


def test_download_datapack(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.datapack = (DATAPACK_FIX / "spec_3_2a.json").read_text(encoding="utf-8")
    p = download_datapack(page, tmp_path, "210")
    assert p.name == "DataPack_210_2026-10-27.json" and load_datapack(p).is_day1


def test_download_rejects_a_maintenance_page(fake_portal_page, tmp_path):
    page, fake = fake_portal_page
    fake.datapack = "<html>維護中</html>"
    with pytest.raises(ValueError):
        download_datapack(page, tmp_path, "210")
    assert not list(tmp_path.iterdir())


def test_parse_orders_as_listed_on_1026():
    o = parse_orders([_listed()])
    assert o.date == date(2026, 10, 27) and len(o.orders) == 21
    assert ("2330", "BUY", 83000) in o.orders


def test_parse_orders_rejects_a_partial_list():
    d = _listed()
    d["results"] = d["results"][:20]          # the count still says 21
    with pytest.raises(ValueError):
        parse_orders([d])


def test_orders_diff_is_empty_when_the_platform_lists_the_dplan():
    o = parse_orders([_listed()])
    assert orders_diff(_dplan(o.orders), o) == []


def test_orders_diff_names_every_difference():
    o = parse_orders([_listed()])
    mine = [x for x in o.orders if x[0] not in ("2330", "1216")] + [("2330", "BUY", 82000), ("4979", "BUY", 21000)]
    diff = orders_diff(_dplan(mine), o)
    assert len(diff) == 3
    assert any("2330" in d and "82,000" in d and "83,000" in d for d in diff)
    assert any("1216" in d and "只在平台" in d for d in diff)
    assert any("4979" in d and "只在 D-Plan" in d for d in diff)


def test_submitted_orders_reads_every_page(fake_portal_page):
    page, fake = fake_portal_page
    d = _listed()
    fake.orders_pages = [d | {"results": d["results"][:15], "next": BASE + "/api/portfolio/orders/?page=2"},
                         d | {"results": d["results"][15:], "previous": BASE + "/api/portfolio/orders/"}]
    o = submitted_orders(page)
    assert o.date == date(2026, 10, 27) and len(o.orders) == 21


def _fills() -> dict:
    """`/api/portfolio/trades/` on 11/3 afternoon: every fill of the first five trading days, newest first."""
    return json.loads((FIX / "trades_20261103.json").read_text(encoding="utf-8"))


def test_parse_trades_as_read_on_1103():
    rows = parse_trades([_fills()])
    assert len(rows) == 34 and [r["trade_date"] for r in rows] == sorted(r["trade_date"] for r in rows)
    tsmc = next(r for r in rows if r["code"] == "2330")
    assert (tsmc["trade_date"], tsmc["side"], tsmc["name"], tsmc["shares"], tsmc["price"]) ==         ("2026-10-27", "BUY", "台積電", 83000, 2392.0801)
    sold = [(r["trade_date"], r["code"], r["shares"], r["tax"] > 0) for r in rows if r["side"] == "SELL"]
    assert sold == [("2026-10-30", "3037", 13000, True), ("2026-11-02", "3037", 5000, True),
                    ("2026-11-02", "3081", 13000, True), ("2026-11-02", "3264", 134000, True)]


def test_parse_trades_rejects_a_partial_list():
    d = _fills()
    d["results"] = d["results"][:30]          # the count still says 34
    with pytest.raises(ValueError):
        parse_trades([d])


def test_portal_trades_reads_every_page(fake_portal_page):
    page, fake = fake_portal_page
    d = _fills()
    fake.trades_pages = [d | {"results": d["results"][:20], "next": BASE + "/api/portfolio/trades/?page=2"},
                         d | {"results": d["results"][20:], "previous": BASE + "/api/portfolio/trades/"}]
    t = portal_trades(page)
    assert len(t["rows"]) == 34 and t["summary"]["fee"] == 1545701.22 and t["corporate_actions"]["count"] == 0
