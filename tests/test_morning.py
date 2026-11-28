from datetime import date, datetime, time, timedelta

import agent.run_daily as rd
from agent.config import load_strategy
from agent.day import _read_panel, prepare_day
from agent.ingest.intl import IntlQuote, expected_us_session
from agent.ingest.taifex import FuturesNight
from agent.journal import append_journal, load_journal, regime_state
from agent.morning import morning_triggers, wait_us_data
from agent.prompt.build import _read
from agent.timeutil import TPE
from tests.llm_helpers import FakeRunner, decision_for, err, ok
from tests.world_helpers import NOW, FakeFlowPortal, fixture_fetchers, run_day1, write_day2_pack

US_DAY = date(2026, 10, 27)
MORNING = datetime(2026, 10, 28, 5, 40, tzinfo=TPE)
CFG = load_strategy()["morning_triggers"]


def iq(symbol: str, chg: float, close: float = 100.0, prev: float | None = None, day: date = US_DAY) -> IntlQuote:
    return IntlQuote(symbol, day, close, prev if prev is not None else close / (1 + chg), chg)


QUIET = {s: iq(s, 0.0) for s in ("^SOX", "TSM", "^TNX", "BZ=F")}


class FakeClock:
    def __init__(self, t: datetime):
        self.t = t

    def now(self) -> datetime:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += timedelta(seconds=s)


def test_each_trigger():
    q = {"^SOX": iq("^SOX", -0.031), "TSM": iq("TSM", 0.0), "^TNX": iq("^TNX", 0.0, close=4.40, prev=4.24),
         "BZ=F": iq("BZ=F", 0.01)}
    kinds = {t.kind for t in morning_triggers(q, None, US_DAY, [], {"version": "llm"}, False, CFG)}
    assert kinds == {"sox", "us10y"}


def test_quiet_night_triggers_nothing():
    assert morning_triggers(QUIET, None, US_DAY, [], {"version": "llm"}, False, CFG) == []


def test_program_only_night_and_day1_trigger():
    kinds = {t.kind for t in morning_triggers(QUIET, None, US_DAY, [], {"version": "program"}, True, CFG)}
    assert kinds == {"program_only", "day1"}


def test_event_day_triggers():
    assert morning_triggers(QUIET, None, date(2026, 10, 28), [{"date": date(2026, 10, 28), "label": "FOMC"}],
                            {"version": "llm"}, False, CFG)


def test_the_us_midterm_triggers_the_morning_after_wall_street_trades_on_the_results():
    # 11/3 投票，計票在台灣 11/4 白天；美股 11/4 那個交易時段才反映結果，所以 11/5 清晨輪重新判斷
    events, holidays = load_strategy()["morning_events"], [date(2026, 11, 26)]

    def event_triggers(trade_date: date, seen: str) -> list[str]:
        us = expected_us_session(trade_date, holidays)
        quiet = {s: iq(s, 0.0, day=us) for s in QUIET}
        return [t.detail for t in morning_triggers(quiet, None, us, events, {"version": "llm", "us_session": seen},
                                                   False, CFG) if t.kind == "event"]

    assert event_triggers(date(2026, 11, 5), "2026-11-03") == ["美國期中選舉結果（美國 2026-11-04）"]
    assert event_triggers(date(2026, 11, 4), "2026-11-02") == []


def test_the_morning_prompt_says_what_big_nights_did_next():
    """docs/research/txf-night-2026-10-29.md: big up nights carried on over the next days, big down nights did not and
    the deepest rebounded within a week; most of the night is already in the day's average price."""
    text = _read("modes/final.md")
    assert "夜盤大漲" in text and "夜盤大跌" in text and "成交均價" in text
    assert "不要因為夜盤大跌就砍部位" in text and "急著獲利了結" in text


def test_late_us_data_means_no_trigger():          # Review Focus 5
    clock = FakeClock(datetime(2026, 10, 28, 5, 30, tzinfo=TPE))
    quotes, ready = wait_us_data(lambda: {}, US_DAY, clock.now, clock.sleep, time(6, 15), 300)
    assert not ready and clock.now() >= datetime(2026, 10, 28, 6, 15, tzinfo=TPE)


def test_thanksgiving_morning_expects_the_day_before():           # Review Focus 5
    expected = expected_us_session(date(2026, 11, 27), [date(2026, 11, 26)])
    assert expected == date(2026, 11, 25)
    clock = FakeClock(datetime(2026, 11, 27, 5, 30, tzinfo=TPE))
    _, ready = wait_us_data(lambda: {"^SOX": iq("^SOX", 0.0, day=date(2026, 11, 25))}, expected, clock.now, clock.sleep,
                            time(6, 15), 300)
    assert ready


def test_no_new_us_session_since_last_night_triggers_nothing():   # 11/27, and Monday after the Sunday evening run
    q = {s: iq(s, -0.05, day=date(2026, 11, 25)) for s in ("^SOX", "TSM", "BZ=F")}
    events = [{"date": date(2026, 11, 25), "label": "已經在前一晚看過"}]
    assert morning_triggers(q, None, date(2026, 11, 25), events, {"version": "llm", "us_session": "2026-11-25"},
                            False, CFG) == []


def test_a_night_session_seen_last_night_does_not_trigger_again():
    night = FuturesNight(date(2026, 10, 28), 23000.0, 23400.0, 23400.0 / 23000.0 - 1)
    seen = {"version": "llm", "night_session": "2026-10-28"}
    assert morning_triggers(QUIET, night, US_DAY, [], seen, False, CFG) == []
    assert [t.kind for t in morning_triggers(QUIET, night, US_DAY, [], {"version": "llm"}, False, CFG)] == ["txf"]


def test_the_next_day_starts_from_the_version_that_stood():
    recs = [{"trade_date": "2026-10-27", "mode": "prelim", "status": "ok", "regime_used": "neutral"},
            {"trade_date": "2026-10-28", "mode": "prelim", "status": "ok", "regime_used": "neutral"},
            {"trade_date": "2026-10-28", "mode": "final", "status": "ok", "regime_used": "risk_off"},
            {"trade_date": "2026-10-28", "mode": "final", "status": "kept"}]
    assert regime_state(recs) == ("risk_off", 1, -1)


def _day2_world(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    decision = decision_for(prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW))
    return paths, frame, taiex, decision


def test_a_morning_reads_its_state_from_earlier_trade_dates(tmp_path):
    """Last night's record for the same trade date is not the day before: the regime change, the turnover cap
    and the holding days are measured against the holdings in the DataPack."""
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    evening = prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    other = next(r for r in ("risk_off", "neutral", "risk_on") if r != evening.regime.suggested)
    append_journal(paths.memory_dir, {"trade_date": "2026-10-28", "mode": "prelim", "status": "ok",
                                      "regime_used": other, "holdings_since": {}, "final_weights": {}})
    morning = prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), MORNING, mode="final")
    assert morning.changed == evening.changed and morning.hdays == evening.hdays


def test_run_final_keeps_last_night_when_llm_fails(tmp_path):     # Review Focus 1
    paths, frame, taiex, decision = _day2_world(tmp_path)
    rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, runner=FakeRunner([ok(decision)]),
                  llm=True)
    before = {p.name: p.read_bytes() for p in paths.outbox_dir.iterdir()}
    fetchers = fixture_fetchers(frame, taiex, intl={"^SOX": iq("^SOX", -0.04, day=date(2026, 10, 27))})
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, MORNING, portal=portal,
                       runner=FakeRunner([err("rate_limit")]), sleep_fn=lambda s: None, llm=True)
    assert out.status == "ok" and portal.submitted == []
    assert {p.name: p.read_bytes() for p in paths.outbox_dir.iterdir()} == before
    assert load_journal(paths.memory_dir)[-1]["triggers"][0]["kind"] == "sox"


def test_run_final_submits_a_triggered_llm_version(tmp_path):
    paths, frame, taiex, decision = _day2_world(tmp_path)
    rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, runner=FakeRunner([ok(decision)]),
                  llm=True)
    sox = float(_read_panel(paths.history_dir / "market_panel.csv")["SOX"].dropna().iloc[-1])
    fetchers = fixture_fetchers(frame, taiex, intl={"^SOX": iq("^SOX", -0.04, close=sox * 0.96)})
    runner = FakeRunner([ok(decision_for(prepare_day(date(2026, 10, 28), paths, fetchers, MORNING, mode="final")))])
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, MORNING, portal=portal, runner=runner,
                       sleep_fn=lambda s: None, llm=True)
    rec = load_journal(paths.memory_dir)[-1]
    assert out.status == "ok" and len(portal.submitted) == 1, (out.issues, out.notes)
    assert rec["mode"] == "final" and rec["version"] == "llm" and [t["kind"] for t in rec["triggers"]] == ["sox"]
    assert rec["us_session"] == "2026-10-27"
    packet = runner.calls[0]["user_input"]
    assert "- 清晨觸發：費半 -4.00%" in packet and "## 8. 前一晚的決策\n- 前一晚送出的是 LLM 版" in packet
    assert (paths.outbox_dir / out.dplan_path.name).read_bytes() == out.dplan_path.read_bytes()


def test_day1_morning_resizes_cash_without_the_llm(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    fetchers = fixture_fetchers(frame, taiex)
    fetchers.txf = lambda day, store, asof=None: (FuturesNight(day, 23000.0, 23460.0, 0.02), [])
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27")
    out = rd.run_final(date(2026, 10, 27), paths, fetchers, datetime(2026, 10, 27, 5, 40, tzinfo=TPE), portal=portal,
                       sleep_fn=lambda s: None)
    journal = load_journal(paths.memory_dir)
    assert out.status == "ok" and len(portal.submitted) == 1
    assert journal[-1]["mode"] == "final" and journal[-1]["version"] == "program"
    assert journal[-1]["day1_f"] != journal[-2]["day1_f"]


def test_final_keeps_retrying_until_0830_while_waiting(tmp_path, monkeypatch):     # 設計 §3：清晨每 30 分鐘再試
    from tests.world_helpers import make_world
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    slept = []
    monkeypatch.setattr(rd._time, "sleep", slept.append)
    monkeypatch.setattr(rd, "now_tpe", lambda: datetime(2026, 10, 28, 5, 30, tzinfo=TPE))
    outs = [rd.RunOutcome("waiting_settlement", None, [], ["還沒有前一日結算"]), rd.RunOutcome("ok", None, [], [])]
    monkeypatch.setattr(rd, "run_final", lambda *a, **k: outs.pop(0))
    assert rd.main(["--mode", "final", "--no-portal"]) == 0 and slept == [1800] and not outs
