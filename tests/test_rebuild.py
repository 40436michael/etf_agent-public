"""The lag mode's one-time rebuild allowance, derived from a reservation log (11/3 offense spec §3.2)."""
import json
from datetime import date, datetime

from agent.features.rebuild import (REBUILD_FILE, load_rebuild_log, note_release, rebuild_allowed, rebuild_state,
                                    reserve)
from agent.timeutil import TPE

NOW = datetime(2026, 11, 4, 19, 40, tzinfo=TPE)
D4, D5, D6, D10, D11 = (date(2026, 11, d) for d in (4, 5, 6, 10, 11))


def _reserved(tmp_path, day=D5):
    reserve(tmp_path, day, NOW, {"mode": "prelim", "version": "program"})
    return load_rebuild_log(tmp_path)


def test_no_reservation_is_available(tmp_path):
    assert load_rebuild_log(tmp_path) == []
    s = rebuild_state([], D5, D4, "executed", None)
    assert s == "available" and rebuild_allowed(s)


def test_the_reserved_day_itself_may_rebuild_again(tmp_path):
    s = rebuild_state(_reserved(tmp_path), D5, D4, "executed", None)
    assert s == "reserved" and rebuild_allowed(s)


def test_a_second_evening_run_for_the_same_day_still_rebuilds(tmp_path):
    log = _reserved(tmp_path)
    reserve(tmp_path, D5, NOW, {"mode": "prelim", "version": "llm"})
    assert len(load_rebuild_log(tmp_path)) == 2
    assert rebuild_state(load_rebuild_log(tmp_path), D5, D4, "executed", None) == rebuild_state(log, D5, D4, "executed",
                                                                                                None) == "reserved"


def test_another_day_while_reserved_is_used(tmp_path):
    s = rebuild_state(_reserved(tmp_path), D6, D4, "executed", None)       # 11/5 not settled yet as far as we know
    assert s == "used" and not rebuild_allowed(s)


def test_executed_with_excluded_codes_is_used(tmp_path):
    log = note_release(tmp_path, _reserved(tmp_path), D5, "executed", NOW)
    assert rebuild_state(log, D6, D5, "executed", None) == "used"


def test_voided_or_none_is_released_and_stays_released(tmp_path):
    for outcome in (" Voided ", "NONE"):
        folder = tmp_path / outcome.strip()
        folder.mkdir()
        log = note_release(folder, _reserved(folder), D5, outcome, NOW)
        assert [r["kind"] for r in log] == ["reserve", "release"]
        assert rebuild_state(log, D6, D5, outcome, None) == "released" and rebuild_allowed("released")
        assert rebuild_state(load_rebuild_log(folder), date(2026, 11, 9), D6, "executed", None) == "released"


def test_unknown_missing_or_odd_outcomes_are_used(tmp_path):
    log = _reserved(tmp_path)
    for outcome in ("unknown", "", "partial", None):
        assert note_release(tmp_path, log, D5, outcome, NOW) == log
        assert rebuild_state(log, D6, D5, outcome, None) == "used"


def test_rerun_is_idempotent(tmp_path):
    log = _reserved(tmp_path)
    log = note_release(tmp_path, log, D5, "voided", NOW)
    log = note_release(tmp_path, log, D5, "voided", NOW)
    assert [r["kind"] for r in load_rebuild_log(tmp_path)] == ["reserve", "release"]
    assert rebuild_state(log, D6, D5, "voided", None) == "released"


def test_crash_after_submit_counts_as_used(tmp_path):
    """The reservation went to disk before the submit; the run died before its journal line."""
    log = _reserved(tmp_path)
    assert not (tmp_path / "journal.jsonl").exists()
    assert rebuild_state(log, D6, D5, "unknown", None) == "used"
    assert rebuild_state(log, D6, D5, "executed", None) == "used"


def test_rearm_allows_one_more(tmp_path):
    log = note_release(tmp_path, _reserved(tmp_path), D5, "executed", NOW)
    assert rebuild_state(log, D11, D10, "executed", None) == "used"
    assert rebuild_state(log, D11, D10, "executed", D10) == "available"


def test_a_broken_line_is_skipped(tmp_path):
    _reserved(tmp_path)
    with open(tmp_path / REBUILD_FILE, "a", encoding="utf-8") as f:
        f.write("not json\n")
    log = load_rebuild_log(tmp_path)
    assert len(log) == 1 and json.loads((tmp_path / REBUILD_FILE).read_text(encoding="utf-8").splitlines()[0])["trade_date"] \
        == "2026-11-05"


def test_a_rebuild_voided_for_funds_or_compliance_stays_used(tmp_path):
    used_on = ("insufficient_funds", "compliance_fail")       # the rebuild itself was the trouble: it would void again
    for reason in used_on:
        log = note_release(tmp_path / reason, _reserved(tmp_path / reason), D5, "voided", NOW, (reason,), used_on)
        assert [r["kind"] for r in log] == ["reserve"]
        assert rebuild_state(log, D10, D5, "voided", None, (reason,), used_on) == "used"


def test_a_rebuild_voided_for_another_reason_is_released(tmp_path):
    used_on = ("insufficient_funds", "compliance_fail")
    log = note_release(tmp_path, _reserved(tmp_path), D5, "voided", NOW, ("dplan_round_lot",), used_on)
    assert [r["kind"] for r in log] == ["reserve", "release"]
    assert rebuild_state(log, D10, D6, "executed", None) == "released"
