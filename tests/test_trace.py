"""每一輪把各步驟的時間寫進 runs/trace.log（11/18：19:30 晚上輪 19:30:30 啟動，到 21:18 才開瀏覽器，中間沒有任何紀錄，
看不出卡在哪裡）。只有 main() 會打開它，直接呼叫各輪的測試與臨時腳本什麼都不寫。"""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import agent.llm.claude_runner as cr
import agent.portal.session as ps
import agent.run_daily as rd
from agent import trace
from agent.config import load_llm
from agent.timeutil import TPE
from tests.world_helpers import fixture_fetchers, make_world, write_pack


@pytest.fixture(autouse=True)
def off():
    yield
    trace.stop()


def _rows(path):
    return [ln.split("\t") for ln in path.read_text(encoding="utf-8").splitlines()]


def test_nothing_is_written_until_a_run_turns_it_on(tmp_path):
    f = tmp_path / "trace.log"
    trace.mark("download")
    with trace.span("國際行情"):
        pass
    trace.start(f, "prelim")
    trace.stop()
    trace.mark("download")
    assert [r[3] for r in _rows(f)] == ["start"]


def test_a_span_writes_its_start_and_how_long_it_took(tmp_path):
    f = tmp_path / "trace.log"
    trace.start(f, "prelim")
    with trace.span("browser launch"):
        pass
    rows = _rows(f)
    assert [r[3] for r in rows[1:]] == ["browser launch", "browser launch"]
    assert rows[1][4] == "start" and rows[2][4].startswith("done ") and rows[2][4].endswith("s")
    assert all(r[2] == "prelim" and r[1].isdigit() for r in rows)
    assert datetime.fromisoformat(rows[1][0]).tzinfo is not None


def test_a_failing_span_says_so_and_lets_the_error_through(tmp_path):
    f = tmp_path / "trace.log"
    trace.start(f, "prelim")
    with pytest.raises(TimeoutError):
        with trace.span("browser launch"):
            raise TimeoutError("Timeout 180000ms exceeded")
    last = _rows(f)[-1]
    assert last[3] == "browser launch" and last[4].startswith("failed after ") and "TimeoutError" in last[4]


def test_the_start_line_says_when_the_process_was_created(tmp_path):
    created = trace.process_created()
    now = datetime.now(timezone.utc)
    assert created is not None and now - timedelta(days=1) < created <= now      # Windows, as on the scheduled PC
    trace.start(tmp_path / "trace.log", "final")
    assert f"process created {created.astimezone(TPE):%H:%M:%S}" in _rows(tmp_path / "trace.log")[0][4]


def test_an_unwritable_trace_never_stops_the_run(tmp_path):
    trace.start(tmp_path / "missing" / "trace.log", "prelim")
    trace.mark("download")
    with trace.span("報價"):
        pass


def test_an_evening_run_leaves_its_steps_and_sources_in_the_trace(tmp_path, monkeypatch):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    monkeypatch.setattr(rd, "default_fetchers", lambda p: fixture_fetchers(frame, taiex))
    monkeypatch.setattr(rd, "notify", lambda title, message, level="info": None)
    monkeypatch.setattr(rd, "_announced", set())
    monkeypatch.setattr(rd, "now_tpe", lambda: datetime(2026, 10, 25, 19, 30, tzinfo=TPE))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    assert rd.main(["--mode", "prelim", "--no-portal", "--no-llm"]) == 0
    f = paths.runs_dir / "trace.log"
    steps = [r[3] for r in _rows(f)]
    assert steps[0] == "start" and steps[-1] == "end" and "ok" in _rows(f)[-1][4]
    assert {"lock", "attempt", "報價", "國際行情", "prepare", "program", "review"} <= set(steps)
    trace.mark("after the run")                                      # main turns it off again
    assert [r[3] for r in _rows(f)][-1] == "end"


def test_the_browser_launch_is_timed(tmp_path, monkeypatch):
    class Page:
        def set_default_timeout(self, ms):
            pass

    context = SimpleNamespace(pages=[Page()], close=lambda: None)
    pw = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **k: context))

    @contextmanager
    def fake_playwright():
        yield pw

    monkeypatch.setattr(ps, "sync_playwright", fake_playwright)
    trace.start(tmp_path / "trace.log", "check")
    with ps.open_portal({"profile_dir": str(tmp_path / "profile"), "timeouts": {"navigation_s": 60}}):
        pass
    rows = _rows(tmp_path / "trace.log")[1:]
    assert [(r[3], r[4].split(" ")[0]) for r in rows] == [
        ("browser", "starting"), ("browser launch", "start"), ("browser launch", "done"), ("browser", "closed")]


def test_a_claude_call_is_timed(tmp_path, monkeypatch):
    class Proc:
        returncode = 0

        def communicate(self, *a, **k):
            return "", ""

    monkeypatch.setattr(cr.subprocess, "Popen", lambda *a, **k: Proc())
    monkeypatch.setattr(cr, "get_secret", lambda name: "token")
    monkeypatch.setattr(cr, "preflight", lambda work_dir: [])        # tmp_path sits under the home folder's .claude
    trace.start(tmp_path / "trace.log", "prelim")
    cr.run_structured("packet", "system", {}, run_dir=tmp_path / "run", cfg=load_llm() | {"work_dir": str(tmp_path)})
    assert [(r[3], r[4].split(" ")[0]) for r in _rows(tmp_path / "trace.log")[1:]] == [("claude", "start"),
                                                                                         ("claude", "done")]
