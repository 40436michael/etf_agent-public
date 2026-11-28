import json
from datetime import date

import pytest

import agent.run_daily as rd
from agent.journal import load_journal
from agent.portal.api import parse_trades
from agent.portal.session import PortalChanged
from tests.world_helpers import FIX, NOW, FakeFlowPortal, fixture_fetchers, make_world, write_pack


@pytest.fixture
def quiet(quiet_notifications):
    return quiet_notifications


def _trades(n: int = 34) -> dict:
    """What Portal.trades() returns, from the fills the portal listed on 11/3 (the first n of them)."""
    page = json.loads((FIX.parent / "portal" / "trades_20261103.json").read_text(encoding="utf-8"))
    return {"summary": page["summary"], "corporate_actions": page["corporate_actions"],
            "rows": parse_trades([page])[:n]}


def test_prelim_downloads_the_pack_and_submits_the_program_version(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    portal = FakeFlowPortal(pack=FIX / "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    out = rd.run_prelim(None, paths, fixture_fetchers(frame, taiex), NOW, portal=portal)
    assert out.status == "ok" and [p.name for p, _ in portal.submitted] == [out.dplan_path.name]
    assert load_journal(paths.memory_dir)[-1]["submissions"][0]["submitted"] is True


def test_submit_failure_keeps_the_file_and_asks_for_manual_upload(tmp_path, quiet):    # Review Focus 2
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    portal = FakeFlowPortal(fail=PortalChanged("button not found"))
    out = rd.run_prelim(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW, portal=portal)
    assert out.status == "ok" and (paths.outbox_dir / out.dplan_path.name).exists()
    assert any(level == "error" and "手動上傳" in msg for level, _, msg in quiet)


def test_the_evening_run_keeps_every_fill(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    portal = FakeFlowPortal(pack=FIX / "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27", fills=_trades())
    rd.run_prelim(None, paths, fixture_fetchers(frame, taiex), NOW, portal=portal)
    kept = json.loads((paths.memory_dir / "fills.json").read_text(encoding="utf-8"))
    assert kept["rows"] == _trades()["rows"] and kept["count"] == 34 and kept["summary"]["tax"] == 232792.87
    assert kept["fetched_at"].startswith("2026-")


def test_a_shorter_fill_list_never_replaces_the_kept_one(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    rd._fills(FakeFlowPortal(fills=_trades()), paths)
    rd._fills(FakeFlowPortal(fills=_trades(30)), paths)
    assert json.loads((paths.memory_dir / "fills.json").read_text(encoding="utf-8"))["count"] == 34
    assert [(level, title) for level, title, msg in quiet if "30" in msg and "34" in msg] == [("info", "成交紀錄沒有更新")]


def test_unreadable_fills_leave_the_evening_run_alone(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    portal = FakeFlowPortal(pack=FIX / "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27",
                            fills=RuntimeError("the trades page changed"))
    out = rd.run_prelim(None, paths, fixture_fetchers(frame, taiex), NOW, portal=portal)
    assert out.status == "ok" and len(portal.submitted) == 1 and not (paths.memory_dir / "fills.json").exists()
    assert [(level, title) for level, title, _ in quiet if "成交" in title] == [("info", "成交紀錄沒有更新")]


def test_check_resubmits_when_the_platform_has_nothing(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    (paths.outbox_dir / "D-Plan_TEAM_11291_2026-10-27.json").write_text("{}", encoding="utf-8")
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="missing")
    assert rd.run_check(paths, date(2026, 10, 27), portal=portal).status == "ok" and len(portal.submitted) == 1


def test_check_is_quiet_when_already_submitted(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="submitted")
    assert rd.run_check(paths, date(2026, 10, 27), portal=portal).status == "ok" and not portal.submitted and not quiet


ORDERS = [("2330", "BUY", 83000), ("2376", "BUY", 243000)]


def _outbox(paths, orders=ORDERS):
    p = paths.outbox_dir / "D-Plan_TEAM_11291_2026-10-27.json"
    p.write_text(json.dumps({"trade_date": "2026-10-27",
                             "orders": [{"ticker": c, "side": s, "shares": n} for c, s, n in orders]}), encoding="utf-8")
    return p


def test_check_finds_the_listed_orders_match_and_stays_quiet(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    _outbox(paths)
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="submitted", listed=ORDERS)
    out = rd.run_check(paths, date(2026, 10, 27), portal=portal)
    assert out.status == "ok" and not portal.submitted and not quiet and "一致" in out.notes[0]


def test_check_resubmits_when_the_listed_orders_differ(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    path = _outbox(paths)
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="submitted",
                            listed=[("2330", "BUY", 82000), ("2376", "BUY", 243000)])
    out = rd.run_check(paths, date(2026, 10, 27), portal=portal)
    assert out.status == "ok" and [p for p, _ in portal.submitted] == [path]
    assert any(level == "error" and "2330" in msg for level, _, msg in quiet)


def test_check_reports_a_difference_it_can_no_longer_fix(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    _outbox(paths)
    portal = FakeFlowPortal(window_open=False, trading_day="2026-10-27", dplan_status="submitted",
                            listed=[("2330", "BUY", 82000)])
    out = rd.run_check(paths, date(2026, 10, 27), portal=portal)
    assert out.status == "failed" and not portal.submitted and [q[0] for q in quiet] == ["error"]


def test_check_only_warns_when_the_orders_cannot_be_compared(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    _outbox(paths)
    unreadable = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="submitted")
    other_day = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="submitted",
                               listed=[("2330", "BUY", 82000)], listed_day="2026-10-28")
    outs = [rd.run_check(paths, date(2026, 10, 27), portal=p) for p in (unreadable, other_day)]
    assert all(o.status == "ok" for o in outs) and not unreadable.submitted and not other_day.submitted
    assert [q[0] for q in quiet] == ["warning", "warning"]


class _ListsAfterSubmit(FakeFlowPortal):
    """A platform whose list does not show what was just sent: the old orders still, or nothing readable."""

    def __init__(self, after, **kw):
        super().__init__(**kw)
        self.after = after

    def submit(self, path, trade_date, shots_dir):
        r = super().submit(path, trade_date, shots_dir)
        self.listed = self.after
        return r


def test_check_raises_the_alarm_when_a_resubmission_does_not_fix_the_orders(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    _outbox(paths)
    old = [("2330", "BUY", 82000)]
    portal = _ListsAfterSubmit(old, window_open=True, trading_day="2026-10-27", dplan_status="submitted", listed=old)
    out = rd.run_check(paths, date(2026, 10, 27), portal=portal)
    assert out.status == "failed" and len(portal.submitted) == 1 and quiet[-1][0] == "error"


def test_check_only_warns_when_the_orders_cannot_be_read_after_resubmitting(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    _outbox(paths)
    portal = _ListsAfterSubmit(None, window_open=True, trading_day="2026-10-27", dplan_status="submitted",
                               listed=[("2330", "BUY", 82000)])
    out = rd.run_check(paths, date(2026, 10, 27), portal=portal)
    assert out.status == "ok" and len(portal.submitted) == 1 and quiet[-1][0] == "warning"


def test_check_only_warns_about_an_unreadable_outbox_file(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    (paths.outbox_dir / "D-Plan_TEAM_11291_2026-10-27.json").write_text('{"orders": [{"ticker": "2330"}]}',
                                                                       encoding="utf-8")
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-27", dplan_status="submitted", listed=ORDERS)
    out = rd.run_check(paths, date(2026, 10, 27), portal=portal)
    assert out.status == "ok" and not portal.submitted and [q[0] for q in quiet] == ["warning"]


def test_dry_run_never_opens_the_portal(tmp_path, monkeypatch):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    monkeypatch.setattr(rd, "default_fetchers", lambda p: fixture_fetchers(frame, taiex))

    def no_portal(*args, **kwargs):
        raise AssertionError("dry run opened the portal")

    monkeypatch.setattr(rd, "RealPortal", no_portal)
    pack = FIX.parent / "run" / "day1_TEAM_11291.json"
    assert rd.main(["--mode", "prelim", "--trade-date", "2026-10-27", "--datapack", str(pack), "--dry-run"]) == 0
