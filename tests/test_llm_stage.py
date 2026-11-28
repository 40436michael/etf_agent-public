from datetime import date

import pytest

import agent.run_daily as rd
from agent.day import prepare_day
from agent.journal import load_journal
from agent.llm_stage import run_llm_version
from tests.llm_helpers import FakeRunner, day2, decision_for, err, ok, too_big  # noqa: F401  (day2 is a fixture)
from tests.world_helpers import NOW, FakeFlowPortal, fixture_fetchers, run_day1, write_day2_pack


@pytest.fixture
def quiet(quiet_notifications):
    return quiet_notifications


def test_no_override_gives_an_anthropic_dplan(day2):
    day, program = day2
    decision = decision_for(day)
    out = run_llm_version(day, program, runner=FakeRunner([ok(decision)]))
    assert out.status == "ok", (out.error_kind, out.gate_log)
    doc = out.version.doc
    assert doc["agent_metadata"]["model_provider"] == "anthropic" and doc["agent_metadata"]["model_version"] == "claude-opus-5-5"
    assert doc["market_view"]["logic"] == decision["market_view"]["logic"]


def test_over_budget_is_resumed_then_passes(day2):
    day, program = day2
    runner = FakeRunner([ok(decision_for(day, overrides=too_big(day))), ok(decision_for(day))])
    out = run_llm_version(day, program, runner=runner)
    assert out.status == "ok" and out.calls == 2 and runner.calls[1]["resume_session"] == "s1"
    assert "E_TILT" in runner.calls[1]["user_input"]


def test_two_failed_resumes_give_up(day2):                     # Review Focus 1
    day, program = day2
    runner = FakeRunner([ok(decision_for(day, overrides=too_big(day)))] * 3)
    out = run_llm_version(day, program, runner=runner)
    assert out.status == "failed" and out.calls == 3 and out.version is None


def test_quota_stops_without_resume(day2):
    day, program = day2
    out = run_llm_version(day, program, runner=FakeRunner([err("rate_limit")]))
    assert out.status == "failed" and out.calls == 1 and out.error_kind == "quota"


def test_an_exception_never_reaches_the_program_version(day2, monkeypatch):
    day, program = day2
    monkeypatch.setattr("agent.llm_stage.merge_decision", lambda *a, **k: 1 / 0)
    assert run_llm_version(day, program, runner=FakeRunner([ok(decision_for(day))])).status == "failed"


def _day2_world(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    decision = decision_for(prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW))
    return paths, frame, taiex, decision


def test_prelim_submits_llm_after_program_and_restores_on_severe(tmp_path):    # Review Focus 1、3
    paths, frame, taiex, decision = _day2_world(tmp_path)
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28", verdicts=["passed", "severe"])
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, portal=portal,
                        runner=FakeRunner([ok(decision)]), llm=True)
    program_file = paths.runs_dir / "2026-10-28" / "prelim" / out.dplan_path.name
    assert len(portal.submitted) == 2
    assert (paths.outbox_dir / out.dplan_path.name).read_bytes() == program_file.read_bytes()
    assert load_journal(paths.memory_dir)[-1]["version"] == "program"


def test_prelim_keeps_program_when_llm_fails(tmp_path, quiet):            # Review Focus 1
    paths, frame, taiex, _ = _day2_world(tmp_path)
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW,
                        runner=FakeRunner([err("rate_limit")]), llm=True)
    rec = load_journal(paths.memory_dir)[-1]
    assert out.status == "ok" and rec["version"] == "program" and rec["llm"]["error_kind"] == "quota"
    assert any(level == "warning" and "維持程式版" in msg for level, _, msg in quiet)
