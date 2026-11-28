import csv
import json
from datetime import date, datetime

import agent.ingest.calls as cm
import agent.ingest.notices as nm
from agent.dplan.model import SourceRef
from agent.features.facts import asia_event_facts, closed_weekdays, event_facts, event_window
from agent.features.shortlist import Bench, holding_flags
from agent.ingest.calls import Call, fetch_calls, months_for, parse_calls
from agent.ingest.events import record_events
from agent.ingest.notices import Notice, active_notices, fetch_notices, parse_notices
from agent.ingest.snapshots import save_snapshot
from agent.timeutil import TPE
from tests.baseline_helpers import STRATEGY, make_env

CALLS_HTML = """<html><body><table id='myTable' class='hasBorder'>
<thead><tr class='tblHead'><th rowspan='2'>公司代號</th><th rowspan='2'>公司名稱</th><th rowspan='2'>召開法人說明會日期</th>
<th rowspan='2'>召開法人說明會時間</th><th rowspan='2'>召開法人說明會地點</th><th colspan='2'>法人說明會簡報內容</th></tr>
<tr><th>中文檔案</th><th>英文檔案</th></tr></thead><tbody>
<tr><td>2303</td><td>聯電</td><td>115/10/28</td><td>17:00</td><td>線上法說會</td><td></td><td></td></tr>
<tr><td>2308</td><td>台達電</td><td>115/10/05 至 115/10/13</td><td>21:00</td><td>美國</td><td></td><td></td></tr>
<tr><td>2308</td><td>台達電</td><td>115/10/29</td><td>15:00</td><td>台北總部</td><td></td><td></td></tr>
<tr><td>2008</td><td>高興昌</td><td>115/10/23</td><td>14:00</td><td>高雄</td><td></td><td></td></tr>
<tr><td>2008</td><td>高興昌</td><td>115/10/23</td><td>14:00</td><td>高雄</td><td></td><td></td></tr>
<tr><td>6510</td><td>精測</td><td>115/10/28</td><td>未定</td><td>線上</td><td></td><td></td></tr>
</tbody></table></body></html>"""
TWSE_NOTICE = [{"Number": "1", "Code": "2330", "Name": "台積電", "Date": "1151026"},
               {"Number": "0", "Code": "", "Name": "", "Date": ""}]
TWSE_PUNISH = [{"Number": "1", "Date": "1151019", "Code": "3167", "DispositionPeriod": "115/10/20～115/10/27"}]
TPEX_WARNING = [{"Date": "1151022", "SecuritiesCompanyCode": "3374", "CompanyName": "精材"}]
TPEX_DISPOSAL = [{"Date": "1151017", "SecuritiesCompanyCode": "4979", "DispositionPeriod": "1151019~1151023"}]
NAMES = {"2303": "聯電", "2308": "台達電", "6510": "精測", "3374": "精材", "4979": "華星光", "2330": "台積電",
         "2317": "鴻海"}
D = date


def test_calls_parse_each_row_once_with_ranges_and_times():
    calls = parse_calls(CALLS_HTML.encode("utf-8"), "mops.calls.sii")
    assert Call("2303", D(2026, 10, 28), D(2026, 10, 28), "17:00", "mops.calls.sii") in calls
    assert Call("2308", D(2026, 10, 5), D(2026, 10, 13), "21:00", "mops.calls.sii") in calls      # a roadshow
    assert sum(c.code == "2008" for c in calls) == 1                                              # listed twice
    assert next(c for c in calls if c.code == "6510").time == ""                                   # 未定


def test_months_cover_the_window():
    assert months_for(D(2026, 10, 26), D(2026, 11, 2)) == [(2026, 10), (2026, 11)]
    assert months_for(D(2026, 10, 22), D(2026, 10, 30)) == [(2026, 10)]


def test_fetch_calls_reads_both_markets_for_each_month(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(cm, "http_get", lambda url, **kw: asked.append(url) or CALLS_HTML.encode("utf-8"))
    calls, snaps = fetch_calls([(2026, 10), (2026, 11)], tmp_path)
    assert len(asked) == 4 and "TYPEK=sii" in asked[0] and "TYPEK=otc" in asked[1]
    assert "year=115" in asked[0] and "month=11" in asked[2]
    assert [s.key for s in snaps] == ["mops.calls.sii.202610", "mops.calls.otc.202610", "mops.calls.sii.202611",
                                      "mops.calls.otc.202611"]
    assert {c.source for c in calls} == {"mops.calls.sii", "mops.calls.otc"} and len(calls) == 10


def test_attention_rows_carry_their_day_and_empty_rows_are_skipped():
    assert parse_notices(TWSE_NOTICE, "attention", "twse.notice") == [
        Notice("2330", "attention", D(2026, 10, 26), D(2026, 10, 26), "twse.notice")]
    assert parse_notices(TPEX_WARNING, "attention", "tpex.warning")[0].code == "3374"


def test_disposition_periods_in_both_exchange_formats():
    assert parse_notices(TWSE_PUNISH, "disposition", "twse.punish") == [
        Notice("3167", "disposition", D(2026, 10, 20), D(2026, 10, 27), "twse.punish")]
    n = parse_notices(TPEX_DISPOSAL, "disposition", "tpex.disposal")[0]
    assert (n.code, n.start, n.end) == ("4979", D(2026, 10, 19), D(2026, 10, 23))


def test_fetch_notices_reads_one_list(tmp_path, monkeypatch):
    monkeypatch.setattr(nm, "http_get", lambda url, **kw: json.dumps(TPEX_DISPOSAL, ensure_ascii=False).encode())
    got, snaps = fetch_notices("tpex.disposal", tmp_path)
    assert got[0].code == "4979" and got[0].kind == "disposition" and [s.key for s in snaps] == ["tpex.disposal"]


def test_active_notices_keep_recent_attention_and_dispositions_that_reach_the_plan():
    ns = [Notice("A", "attention", D(2026, 10, 14), D(2026, 10, 14), "x"),          # more than a week old
          Notice("B", "attention", D(2026, 10, 22), D(2026, 10, 22), "x"),
          Notice("B", "attention", D(2026, 10, 26), D(2026, 10, 26), "x"),          # the latest one stands
          Notice("C", "disposition", D(2026, 10, 12), D(2026, 10, 19), "y"),        # over before the as-of day
          Notice("D", "disposition", D(2026, 10, 19), D(2026, 10, 26), "y"),
          Notice("E", "disposition", D(2026, 10, 28), D(2026, 11, 4), "y")]         # starts after the trade date
    act = active_notices(ns, D(2026, 10, 26), D(2026, 10, 27))
    assert set(act) == {"B", "D"} and [n.start for n in act["B"]] == [D(2026, 10, 26)]


def test_events_keep_the_time_first_seen(tmp_path):
    path = tmp_path / "history" / "events.csv"
    t1, t2 = datetime(2026, 10, 24, 19, 35, tzinfo=TPE), datetime(2026, 10, 26, 19, 35, tzinfo=TPE)
    call = {"kind": "call", "code": "2303", "date": "2026-10-28", "end": "2026-10-28", "time": "17:00"}
    assert record_events(path, [call], t1) == 1
    assert record_events(path, [call | {"time": "16:00"}, {"kind": "filing", "code": "3264", "detail": "2026Q3"}],
                         t2) == 1
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["time"] == "16:00" and rows[0]["first_seen"] == "2026-10-24T19:35:00+08:00"
    assert (rows[1]["kind"], rows[1]["detail"], rows[1]["first_seen"]) == ("filing", "2026Q3", "2026-10-26T19:35:00+08:00")
    assert b"\r\n" not in path.read_bytes()


def test_the_event_window_runs_from_the_as_of_day_to_three_sessions_after_the_trade_date():
    days = [D(2026, 10, 27), D(2026, 10, 28), D(2026, 10, 29), D(2026, 10, 30), D(2026, 11, 2)]
    assert event_window(D(2026, 10, 26), D(2026, 10, 27), days) == (D(2026, 10, 26), D(2026, 10, 30))
    assert event_window(D(2026, 10, 29), D(2026, 10, 30), days) == (D(2026, 10, 29), D(2026, 11, 2))   # list's end
    assert event_window(D(2026, 10, 22), D(2026, 10, 26), days) == (D(2026, 10, 22), D(2026, 10, 29))  # weekdays


def test_the_calls_fact_lists_holdings_then_the_shortlist_within_the_window():
    calls = [Call("2303", D(2026, 10, 28), D(2026, 10, 28), "17:00", "mops.calls.sii"),
             Call("2308", D(2026, 10, 29), D(2026, 10, 29), "15:00", "mops.calls.sii"),
             Call("2317", D(2026, 10, 26), D(2026, 10, 28), "09:00", "mops.calls.sii"),    # a roadshow: left out
             Call("6510", D(2026, 10, 28), D(2026, 10, 28), "", "mops.calls.otc"),
             Call("2330", D(2026, 11, 12), D(2026, 11, 12), "14:00", "mops.calls.sii"),    # after the window
             Call("3374", D(2026, 10, 28), D(2026, 10, 28), "14:00", "mops.calls.otc")]    # not listed
    facts = event_facts(calls, {}, NAMES, held={"2308"}, listed={"2303", "2308", "2317", "6510", "2330"},
                        window=(D(2026, 10, 26), D(2026, 10, 30)))
    f = facts["evt.calls"]
    assert f.statement == "法說會（10/26–10/30）：持股 2308 台達電 10/29 15:00；短名單 2303 聯電 10/28 17:00、6510 精測 10/28"
    assert f.source_keys == ("mops.calls.otc", "mops.calls.sii") and f.values == {"held": 1, "shortlist": 2}
    assert f.topic == "earnings_calls" and "evt.notices" not in facts


def test_the_notices_fact_marks_holdings_and_cites_only_the_lists_used():
    notices = {"4979": (Notice("4979", "disposition", D(2026, 10, 19), D(2026, 10, 23), "tpex.disposal"),),
               "3374": (Notice("3374", "attention", D(2026, 10, 22), D(2026, 10, 22), "tpex.warning"),),
               "2330": (Notice("2330", "attention", D(2026, 10, 22), D(2026, 10, 22), "twse.notice"),)}
    facts = event_facts([], notices, NAMES, held={"4979"}, listed={"4979", "3374"},
                        window=(D(2026, 10, 22), D(2026, 10, 30)))
    f = facts["evt.notices"]
    assert f.statement == "注意與處置股：持股 4979 華星光（處置 10/19–10/23）；短名單 3374 精材（注意 10/22）"
    assert f.source_keys == ("tpex.disposal", "tpex.warning") and "evt.calls" not in facts


def test_calls_on_days_the_market_was_closed_are_marked():          # 10/23 typhoon: postponed, or not yet priced
    calls = [Call("1303", D(2026, 10, 23), D(2026, 10, 23), "14:00", "mops.calls.sii"),
             Call("6239", D(2026, 10, 27), D(2026, 10, 27), "14:30", "mops.calls.sii")]
    f = event_facts(calls, {}, {"1303": "南亞", "6239": "力成"}, held=set(), listed={"1303", "6239"},
                    window=(D(2026, 10, 22), D(2026, 10, 30)), closed={D(2026, 10, 23), D(2026, 10, 26)})["evt.calls"]
    assert f.statement == "法說會（10/22–10/30）：短名單 1303 南亞 10/23 14:00（休市日）、6239 力成 10/27 14:30"


def test_closed_weekdays_lie_between_the_as_of_day_and_the_trade_date():
    assert closed_weekdays(D(2026, 10, 22), D(2026, 10, 27)) == {D(2026, 10, 23), D(2026, 10, 26)}
    assert closed_weekdays(D(2026, 10, 28), D(2026, 10, 29)) == set()


def test_a_long_calls_list_stays_within_the_dplan_limit():
    names = {str(1000 + i): "某某某某科技" for i in range(60)}
    calls = [Call(c, D(2026, 10, 28), D(2026, 10, 28), "14:00", "mops.calls.sii") for c in names]
    f = event_facts(calls, {}, names, held=set(), listed=set(names), window=(D(2026, 10, 26), D(2026, 10, 30)))["evt.calls"]
    assert len(f.statement) <= 500 and f.statement.endswith("家）") and f.values["shortlist"] == 60


KR = {"checked": D(2026, 10, 31), "events": [
    {"date": D(2026, 11, 1), "time": "08:00", "label": "南韓 10 月出口（全月）", "url": "https://www.motir.go.kr/"},
    {"date": D(2026, 11, 11), "time": "08:00", "label": "南韓 11 月 1–10 日出口", "url": "https://www.customs.go.kr/english/main.do"},
    {"date": D(2026, 11, 23), "time": "08:00", "label": "南韓 11 月 1–20 日出口", "url": "https://www.customs.go.kr/english/main.do"}]}


def test_asia_events_inside_the_window_become_one_fact_with_their_sources():   # the Sunday run before Monday 11/2
    facts, sources = asia_event_facts(KR, (D(2026, 10, 30), D(2026, 11, 5)), datetime(2026, 11, 1, 19, 30, tzinfo=TPE))
    f = facts["evt.asia"]
    assert f.statement == ("亞洲事件（10/30–11/05，台灣時間；行事曆只有日期，數字不在資料包）："
                           "11/01（日）08:00 南韓 10 月出口（全月）（已公布）")
    assert f.source_keys == ("calendar.asia.0",) and f.values == {"released": 1, "upcoming": 0}
    assert sources == {"calendar.asia.0": SourceRef("calendar.asia.0", "other", "https://www.motir.go.kr/",
                                                    datetime(2026, 10, 31, tzinfo=TPE), "亞洲事件行事曆：南韓 10 月出口（全月）")}


def test_an_asia_event_later_that_morning_is_not_yet_released():     # the 05:30 run on 11/11, before the 08:00 release
    facts, sources = asia_event_facts(KR, (D(2026, 11, 10), D(2026, 11, 16)), datetime(2026, 11, 11, 5, 30, tzinfo=TPE))
    assert facts["evt.asia"].statement.endswith("：11/11（三）08:00 南韓 11 月 1–10 日出口")
    assert facts["evt.asia"].values == {"released": 0, "upcoming": 1} and list(sources) == ["calendar.asia.1"]


def test_no_asia_events_in_the_window_leave_no_fact():
    assert asia_event_facts(KR, (D(2026, 11, 2), D(2026, 11, 6)), datetime(2026, 11, 2, 19, 30, tzinfo=TPE)) == ({}, {})
    assert asia_event_facts({}, (D(2026, 11, 2), D(2026, 11, 6)), datetime(2026, 11, 2, 19, 30, tzinfo=TPE)) == ({}, {})


def test_holdings_on_the_exchange_lists_are_flagged():
    uni, feats, _ = make_env()
    held = {"3001": 0.05, "3002": 0.04}
    notices = {"3001": (Notice("3001", "attention", D(2026, 10, 26), D(2026, 10, 26), "tpex.warning"),
                        Notice("3001", "disposition", D(2026, 10, 21), D(2026, 10, 28), "tpex.disposal")),
               "3005": (Notice("3005", "attention", D(2026, 10, 26), D(2026, 10, 26), "tpex.warning"),)}
    flags = holding_flags(held, feats, {}, dict.fromkeys(uni, 10), set(uni), [], {}, Bench(None), [], STRATEGY,
                          notices=notices)
    got = {(f.ticker, f.kind, f.detail) for f in flags if f.kind in ("attention", "disposition")}
    assert got == {("3001", "attention", "交易所公布注意股（10/26）"), ("3001", "disposition", "處置期間 10/21–10/28")}


def _day2(tmp_path):
    from agent.day import prepare_day
    from tests.world_helpers import NOW, fixture_fetchers, run_day1, write_day2_pack
    paths, frame, taiex = run_day1(tmp_path, D(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {"9999": (1000, 50.0)})          # 9999: outside the stock list
    held = sorted(json.loads((paths.memory_dir / "journal.jsonl").read_text(encoding="utf-8").splitlines()[-1])
                  ["holdings"])[0]
    (paths.history_dir / "eps_ytd.csv").write_text(f"season,code,eps\n2026Q3,{held},1.5\n", encoding="utf-8")
    fetchers = fixture_fetchers(frame, taiex)
    at = datetime(2026, 10, 27, 19, 0, tzinfo=TPE)

    def calls(months, store):
        return ([Call(held, D(2026, 10, 29), D(2026, 10, 29), "14:00", "mops.calls.sii")],
                [save_snapshot(store, "mops.calls.sii.202610", "https://mops.test/calls", "mops", at, b"<html/>")])

    def notices(key, store):
        if key != "tpex.disposal":
            return [], []
        return ([Notice(held, "disposition", D(2026, 10, 26), D(2026, 11, 2), key),
                 Notice("9999", "disposition", D(2026, 10, 26), D(2026, 11, 2), key)],
                [save_snapshot(store, key, "https://tpex.test/disposal", "tpex", at, b"[]")])

    fetchers.calls, fetchers.notices = calls, notices
    return prepare_day(D(2026, 10, 28), paths, fetchers, NOW), paths, held


def test_the_day_turns_calls_and_notices_into_facts_flags_and_event_records(tmp_path):
    from agent.prompt.build import build_packet, packet_extras
    day, paths, held = _day2(tmp_path)
    assert f"{held}" in day.facts["evt.calls"].statement and "處置" in day.facts["evt.notices"].statement
    assert day.notices[held][0].kind == "disposition" and "9999" not in day.notices    # sold anyway: no flag
    budget = {"budget": 0.16, "per_name": 0.04, "tsmc_per_name": 0.04, "max_new": 3, "max_drop": 3}
    extras = packet_extras(day, mode="prelim", anchor_label="錨", allowed_regimes=("neutral",),
                           cash_range=(0.05, 0.1), budget=budget)
    packet = build_packet(day, extras)
    assert f"旗標 {held}：處置股（處置期間 10/26–11/02）" in packet and "`evt.calls`" in packet
    assert "南韓 10 月出口" in day.facts["evt.asia"].statement and "`evt.asia`" in packet   # the 11/1 release is in the window
    assert day.sources["calendar.asia.0"].url == "https://www.motir.go.kr/"
    with open(paths.history_dir / "events.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert {(r["kind"], r["code"]) for r in rows} == {("call", held), ("filing", held)}
