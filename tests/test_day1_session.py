from dataclasses import replace
from datetime import date

from agent.day import prepare_day
from agent.ingest.parsing import NoData
from tests.world_helpers import NOW, fixture_fetchers, make_world, write_pack


def _world(tmp_path, sessions: set[date]):
    """History and panel stop at 10/22 (the last run before the 10/23 typhoon); the day-1 pack has no as-of day.
    Official closes exist only for `sessions` (10/22's prices stand in for 10/26's)."""
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    fetchers = fixture_fetchers(frame, taiex)
    official = fetchers.quotes

    def quotes(day, store):
        if day not in sessions:
            raise NoData(f"no official closes for {day}")
        got, snaps = official(frame.index[-1], store)
        return {c: replace(q, day=day) for c, q in got.items()}, snaps

    fetchers.quotes = quotes
    return paths, fetchers


def test_day1_builds_on_the_latest_session_not_the_panels_last_day(tmp_path):
    paths, fetchers = _world(tmp_path, {date(2026, 10, 22), date(2026, 10, 26)})
    day = prepare_day(date(2026, 10, 27), paths, fetchers, NOW)
    assert day.asof == date(2026, 10, 26) and day.history.close.index[-1] == date(2026, 10, 26)


def test_day1_falls_back_to_the_panel_when_no_later_session_has_closes(tmp_path):   # Sunday: 10/26 not traded yet
    paths, fetchers = _world(tmp_path, {date(2026, 10, 22)})
    day = prepare_day(date(2026, 10, 27), paths, fetchers, NOW.replace(day=25))
    assert day.asof == date(2026, 10, 22) and not any("資料日" in title for title, _, _ in day.alerts)


def test_day1_on_the_holiday_evening_builds_on_10_22_without_a_warning(tmp_path):   # 10/26 光復節補假, 10/23 typhoon
    paths, fetchers = _world(tmp_path, {date(2026, 10, 22)})
    day = prepare_day(date(2026, 10, 27), paths, fetchers, NOW)
    assert day.asof == date(2026, 10, 22) and not any("資料日" in title for title, _, _ in day.alerts)
