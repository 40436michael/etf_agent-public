from datetime import date, datetime

import agent.run_daily as rd
from agent.ingest.intl import intl_quote_from_chart
from agent.ingest.yahoo import YahooSeries
from agent.timeutil import TPE
from tests.world_helpers import make_world


def _world(tmp_path, monkeypatch):
    paths, _, _ = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    monkeypatch.setattr(rd, "now_tpe", lambda: datetime(2026, 10, 24, 7, 30, tzinfo=TPE))
    return paths


def test_a_run_waits_for_another_run_to_finish(tmp_path, monkeypatch):       # the 07:30 check after the morning run
    paths = _world(tmp_path, monkeypatch)
    lock = paths.data_dir / "run.lock"
    lock.write_text("05:30", encoding="utf-8")
    slept = []

    def sleep(s):
        slept.append(s)
        if len(slept) == 3:
            lock.unlink()

    monkeypatch.setattr(rd._time, "sleep", sleep)
    assert rd.main(["--mode", "check", "--trade-date", "2026-10-24", "--no-portal"]) == 0 and len(slept) == 3


def test_a_run_still_blocked_after_ten_minutes_says_so(tmp_path, monkeypatch, quiet_notifications):
    paths = _world(tmp_path, monkeypatch)
    (paths.data_dir / "run.lock").write_text("19:29", encoding="utf-8")
    slept = []
    monkeypatch.setattr(rd._time, "sleep", slept.append)
    assert rd.main(["--mode", "prelim", "--no-portal"]) == 2 and sum(slept) >= 600
    assert any(level == "warning" for level, _, _ in quiet_notifications)


def _series(*closes: float) -> YahooSeries:
    days = [date(2026, 10, 26), date(2026, 10, 27)][-len(closes):]
    return YahooSeries("^SOX", days, list(closes), list(closes), [0] * len(closes))


def test_a_quote_that_moved_more_than_15_percent_is_not_trusted():          # one bad vendor print must not trigger
    assert intl_quote_from_chart(_series(5000.0, 7000.0), "^SOX") is None
    assert intl_quote_from_chart(_series(5000.0, 4600.0), "^SOX").chg_pct == 4600.0 / 5000.0 - 1


def test_a_zero_previous_close_is_not_a_quote():
    assert intl_quote_from_chart(_series(0.0, 4600.0), "^SOX") is None
