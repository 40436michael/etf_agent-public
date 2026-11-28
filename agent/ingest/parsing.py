"""Shared parsing helpers for exchange payloads: numbers with commas and Taiwan date formats."""
import re
from datetime import date


class NoData(RuntimeError):
    """The endpoint answered but has no data for that day (holiday, not published yet)."""


def num(s) -> float | None:
    """'1,234.5' → 1234.5; blanks, '--' and other non-numbers → None."""
    s = str(s if s is not None else "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def tw_date(s: str) -> date:
    """Accepts '115年10月22日', '115/10/22', '1151022' (ROC years) and '20261022'."""
    s = str(s).strip()
    m = re.fullmatch(r"(\d{2,3})年(\d{1,2})月(\d{1,2})日", s) or re.fullmatch(r"(\d{2,3})/(\d{1,2})/(\d{1,2})", s)
    if m:
        return date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3)))
    if re.fullmatch(r"\d{8}", s):
        return date(int(s[:4]), int(s[4:6]), int(s[6:]))
    if re.fullmatch(r"\d{6,7}", s):
        return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:]))
    raise ValueError(f"unrecognised date: {s!r}")


def twse_ok(d: dict) -> dict:
    if d.get("stat") != "OK":
        raise NoData(str(d.get("stat")))
    return d


def for_day(d: dict, day: date, what: str) -> dict:
    """The response's own `date` (YYYYMMDD in TWSE's and TPEx's JSON) must be the day asked for: another day's data
    would be stored and reused as that day's."""
    if str(d.get("date")) != f"{day:%Y%m%d}":
        raise NoData(f"{what} is for {d.get('date')}, not {day}")
    return d
