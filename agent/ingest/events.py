"""history/events.csv: earnings calls and quarterly filings with the time a run first saw them (research note A1,
2026-10-24). A filing's own time is not published, so `first_seen` bounds it; a call keeps its scheduled date.
"""
import csv
from datetime import datetime
from pathlib import Path

from agent.timeutil import iso

FIELDS = ("kind", "code", "date", "end", "time", "detail", "first_seen")


def _key(row: dict) -> tuple[str, ...]:
    return tuple(str(row.get(k, "")) for k in ("kind", "code", "date", "detail"))


def record_events(path: Path, events: list[dict], seen_at: datetime) -> int:
    """Add the events not seen before; a known one keeps its first_seen and takes the latest end and time.
    Returns how many were new."""
    rows: dict[tuple[str, ...], dict] = {}
    if path.exists():
        with open(path, encoding="utf-8", newline="") as f:
            rows = {_key(r): r for r in csv.DictReader(f)}
    new = 0
    for e in events:
        k = _key(e)
        if k in rows:
            rows[k] |= {f: str(e[f]) for f in ("end", "time") if f in e}
        else:
            rows[k] = {f: str(e.get(f, "")) for f in FIELDS} | {"first_seen": iso(seen_at)}
            new += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows.values())
    return new
