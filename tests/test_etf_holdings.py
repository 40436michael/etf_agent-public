import csv
from datetime import date

import agent.ingest.etf_holdings as eh
from agent.day import prepare_day
from agent.ingest.etf_holdings import parse_holdings, refresh_etf_csv
from agent.risk.active_share import load_etf_tops
from tests.world_helpers import NOW, fixture_fetchers, make_world, write_pack

DOMESTIC = ("<table><tr><td>持股明細</td></tr><tr><td>資料日期：2026/10/22</td></tr>"
            "<tr><td>個股名稱</td><td>投資比例(%)</td><td>持有股數</td></tr>"
            "<tr><td>台積電(2330.TW)</td><td>11.34</td><td>12,671,000.00</td></tr>"
            "<tr><td>旺矽(6223.TW)</td><td>4.59</td><td>2,504,000.00</td></tr>"
            "<tr><td>NVIDIA(NVDA.US)</td><td>3.54</td><td>4,581.00</td></tr></table>"
            "<script>window.googletag = window.googletag || {cmd: []}; (2454.TW) 9.99</script>").encode()
FOREIGN = ("<div>持股明細 資料日期：2026/10/21 個股名稱 投資比例(%) 持有股數 Tesla(TSLA.US) 8.81 6,565.00 "
           "Alphabet - Class A Common Stock(GOOGL.US) 6.06 3,000.00</div>").encode()


def test_parse_domestic_holdings():
    assert parse_holdings(DOMESTIC) == (date(2026, 10, 22), {"2330": 0.1134, "6223": 0.0459})


def test_a_fund_with_only_foreign_names_has_no_taiwan_weights():
    assert parse_holdings(FOREIGN) == (date(2026, 10, 21), {})


def test_a_page_without_holdings_parses_to_none():
    assert parse_holdings("<html>找不到資料</html>".encode()) is None


def _write(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["etf", "as_of", "ticker", "weight"])
        w.writerows(rows)


def test_refresh_replaces_older_rows_and_keeps_what_it_cannot_fetch(tmp_path, monkeypatch):
    path = tmp_path / "active_etf_top15.csv"
    _write(path, [["A", "2026-10-20", "2330", "0.10"], ["B", "2026-10-21", "2454", "0.08"], ["C", "", "", ""]])
    pages = {"A": (date(2026, 10, 22), {"2330": 0.11, "3037": 0.05}), "C": (date(2026, 10, 21), {})}

    def fetch(etf, store):
        if etf == "B":
            raise RuntimeError("timeout")
        return pages[etf], None

    monkeypatch.setattr(eh, "fetch_holdings", fetch)
    notes = refresh_etf_csv(path, ["A", "B", "C"], tmp_path, date(2026, 10, 22))
    tops, missing = load_etf_tops(path, date(2026, 10, 22), ["A", "B", "C"], 3)
    got = {t.etf: (t.as_of, t.weights) for t in tops}
    assert got == {"A": (date(2026, 10, 22), {"2330": 0.11, "3037": 0.05}), "B": (date(2026, 10, 21), {"2454": 0.08}),
                   "C": (date(2026, 10, 21), {})}
    assert missing == [] and len(notes) == 1 and notes[0].startswith("B")


def test_refresh_stops_asking_after_three_failures_in_a_row(tmp_path, monkeypatch):
    calls = []

    def down(etf, store):
        calls.append(etf)
        raise RuntimeError("MoneyDJ is down")

    monkeypatch.setattr(eh, "fetch_holdings", down)
    notes = refresh_etf_csv(tmp_path / "active_etf_top15.csv", list("ABCDEF"), tmp_path, date(2026, 10, 22))
    assert calls == ["A", "B", "C"] and any("其餘沿用" in n for n in notes)


def test_an_up_to_date_fund_is_not_fetched_again(tmp_path, monkeypatch):
    path = tmp_path / "active_etf_top15.csv"
    _write(path, [["A", "2026-10-22", "2330", "0.10"]])
    monkeypatch.setattr(eh, "fetch_holdings", lambda etf, store: 1 / 0)
    assert refresh_etf_csv(path, ["A"], tmp_path, date(2026, 10, 22)) == []


def test_prepare_day_refreshes_the_holdings_file_first(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    calls = []
    fetchers = fixture_fetchers(frame, taiex)
    fetchers.etf = lambda path, etfs, store, today: calls.append((path.name, len(etfs), today)) or []
    day = prepare_day(date(2026, 10, 27), paths, fetchers, NOW)
    assert calls == [("active_etf_top15.csv", 30, day.asof)]


def test_age_counts_trading_days_so_a_typhoon_and_a_holiday_do_not_expire_the_list(tmp_path):
    path = tmp_path / "active_etf_top15.csv"
    _write(path, [["A", "2026-10-22", "2330", "0.10"], ["B", "2026-10-16", "2454", "0.08"]])
    days = [date(2026, 10, d) for d in (16, 19, 20, 21, 22, 27)]       # 10/23 typhoon, 10/26 holiday
    _, notes = load_etf_tops(path, date(2026, 10, 27), ["A", "B"], 3, trading_days=days)
    assert notes == ["B: 持股日期 2026-10-16 已過期"]
