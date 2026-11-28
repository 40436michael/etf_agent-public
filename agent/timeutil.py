"""Taipei-time helpers. Every timestamp the agent writes uses the schema's +08:00 format."""
from datetime import datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))


def now_tpe() -> datetime:
    return datetime.now(TPE)


def iso(ts: datetime) -> str:
    """Second-precision ISO-8601 in Taipei time, e.g. 2026-10-26T19:30:05+08:00."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=TPE)
    return ts.astimezone(TPE).replace(microsecond=0).isoformat()


def parse_iso(s: str) -> datetime:
    """Parse an ISO-8601 timestamp; fractional seconds are accepted."""
    return datetime.fromisoformat(s)
