"""The lag mode's one-time rebuild allowance (docs/superpowers/specs/2026-11-03-lag-offense-design.md §3.2).

Nothing is counted: every run derives the state again from `memory/lag_rebuild.jsonl` and the DataPack, so a rerun can
neither spend nor return the allowance twice. A version that uses the rebuild writes a `reserve` line to disk before
it goes to the outbox or the portal, so a run that dies after sending still leaves the record. A `release` line is
written once the next DataPack says that trade date's orders were voided or never sent, unless a void reason is one
the rebuild itself causes (`used_on`: insufficient_funds, compliance_fail — a second try would void again, and every
voided day is a strike).

| state     | when                                                                 | may rebuild           |
|-----------|----------------------------------------------------------------------|-----------------------|
| available | no reserved trade date (after the re-arm date), or all released      | yes                   |
| reserved  | the trade date asked about is itself the reserved one                | yes, that date only   |
| used      | another reserved date not released: settled `executed` (some codes   | no                    |
|           | excluded or not), `unknown`, missing or anything else, or not yet    |                       |
|           | settled as far as this DataPack shows                                |                       |
| released  | every other reserved date came back `voided` (no `used_on` reason)   | yes                   |
|           | or `none`                                                            |                       |
"""
import json
import os
from datetime import date, datetime
from pathlib import Path

from agent.timeutil import iso

REBUILD_FILE = "lag_rebuild.jsonl"
RELEASING = ("voided", "none")
KINDS = ("reserve", "release")


def _norm(outcome: str | None) -> str:
    return str(outcome or "").strip().lower()


def _day(r: dict) -> date:
    return date.fromisoformat(str(r["trade_date"]))


def load_rebuild_log(memory_dir: Path) -> list[dict]:
    """Every readable line; a broken one is skipped."""
    path = Path(memory_dir) / REBUILD_FILE
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            if isinstance(r, dict) and r.get("kind") in KINDS:
                _day(r)
                out.append(r)
        except (ValueError, KeyError, TypeError):
            continue
    return out


def _append(memory_dir: Path, record: dict) -> None:
    path = Path(memory_dir) / REBUILD_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())                     # on disk before the version goes anywhere


def reserve(memory_dir: Path, trade_date: date, now: datetime, detail: dict) -> None:
    _append(memory_dir, {"trade_date": str(trade_date), "kind": "reserve", "time": iso(now)} | detail)


def releases(outcome: str | None, void_reasons=(), used_on=()) -> bool:
    """Voided or never sent gives the allowance back, unless a void reason says the rebuild itself was the trouble."""
    return _norm(outcome) in RELEASING and not {_norm(r) for r in void_reasons or ()} & {_norm(r) for r in used_on}


def note_release(memory_dir: Path, log: list[dict], as_of: date | None, outcome: str | None,
                 now: datetime, void_reasons=(), used_on=()) -> list[dict]:
    """When this DataPack settles a reserved trade date (`as_of` is that date) as voided or never sent, record the
    release once; returns the log as it now stands."""
    reserved = {_day(r) for r in log if r["kind"] == "reserve"}
    released = {_day(r) for r in log if r["kind"] == "release"}
    if as_of is None or as_of not in reserved or as_of in released or not releases(outcome, void_reasons, used_on):
        return log
    record = {"trade_date": str(as_of), "kind": "release", "outcome": _norm(outcome), "time": iso(now)}
    _append(memory_dir, record)
    return log + [record]


def rebuild_state(log: list[dict], trade_date: date, as_of: date | None, outcome: str | None,
                  rearm: date | None, void_reasons=(), used_on=()) -> str:
    """available, reserved, used or released (the table above); reservations before `rearm` do not count."""
    reserved = sorted({_day(r) for r in log if r["kind"] == "reserve" and (rearm is None or _day(r) >= rearm)})
    released = {_day(r) for r in log if r["kind"] == "release"}
    if not reserved:
        return "available"
    for t in reserved:
        if t == trade_date or t in released or (as_of == t and releases(outcome, void_reasons, used_on)):
            continue
        return "used"
    return "reserved" if trade_date in reserved else "released"


def rebuild_allowed(state: str) -> bool:
    return state in ("available", "reserved", "released")
