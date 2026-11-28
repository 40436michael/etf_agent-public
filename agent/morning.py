"""The morning round's checks (design §3 data readiness, §6.7 triggers): wait for the overnight US close, then
decide from the numbers alone whether anything moved enough to ask Claude again. Nothing here calls Claude."""
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from agent.ingest.intl import ExtendedQuote, IntlQuote, us_data_ready
from agent.ingest.taifex import FuturesNight

NAMES = {"^SOX": "費半", "TSM": "台積電 ADR", "BZ=F": "布蘭特原油", "NVDA": "輝達"}
VERSION_ZH = {"llm": "LLM 版", "program": "程式版", "hold": "維持持股版"}


@dataclass(frozen=True)
class Trigger:
    kind: str          # sox, tsm, txf, us10y, brent, nvda_ah, tsm_ah, event, program_only, day1
    detail: str


class Clock:
    """`start` moved on by the time slept, or by the real time elapsed when that is longer (fetches take time),
    so a test's no-op sleep still reaches the deadline."""

    def __init__(self, start: datetime, sleep_fn: Callable[[float], None], real: Callable[[], datetime]):
        self.start, self.sleep_fn, self.real = start, sleep_fn, real
        self.t0, self.slept = real(), 0.0

    def now(self) -> datetime:
        return self.start + max(self.real() - self.t0, timedelta(seconds=self.slept))

    def sleep(self, seconds: float) -> None:
        self.sleep_fn(seconds)
        self.slept += seconds


def wait_us_data(fetch: Callable[[], dict], expected: date, now_fn: Callable[[], datetime],
                 sleep_fn: Callable[[float], None], until: time, poll_s: int) -> tuple[dict, bool]:
    """Fetch every `poll_s` seconds until the expected US session's close is there; at `until` give up and say
    not ready (design §3: every 5 minutes from the round's start, 07:30 from 11/13, until `morning.ready_until`)."""
    while True:
        try:
            quotes = fetch()
        except Exception:                    # a failed fetch is a "not yet", not a reason to stop waiting
            quotes = {}
        if us_data_ready(quotes, expected):
            return quotes, True
        now = now_fn()
        if now.time() >= until:
            return quotes, False
        sleep_fn(min(poll_s, (datetime.combine(now.date(), until, now.tzinfo) - now).total_seconds()))


def _hit(x: float, limit: float) -> bool:
    return abs(round(x, 6)) >= limit


def morning_triggers(intl: dict[str, IntlQuote], txf: FuturesNight | None, expected_us: date, events: list[dict],
                     last_record: dict | None, is_day1: bool, cfg: dict) -> list[Trigger]:
    """Design §6.7, in a fixed order. Quotes and events count only for a US session newer than the one last
    night's run already saw (11/27 and Monday mornings bring none), and the night session only if last night's
    run did not have it."""
    last = last_record or {}
    seen = last.get("us_session")
    fresh = seen is None or expected_us > date.fromisoformat(seen)
    q = {s: x for s, x in intl.items() if fresh and x.day == expected_us}
    out = []
    for kind, sym, key in (("sox", "^SOX", "sox_abs"), ("tsm", "TSM", "tsm_adr_abs")):
        if sym in q and _hit(q[sym].chg_pct, cfg[key]):
            out.append(Trigger(kind, f"{NAMES[sym]} {q[sym].chg_pct:+.2%}"))
    if txf is not None and str(txf.day) != last.get("night_session") and _hit(txf.gap_pct, cfg["txf_night_abs"]):
        out.append(Trigger("txf", f"台指期夜盤 {txf.gap_pct:+.2%}"))
    if "^TNX" in q:
        y = q["^TNX"]
        bp = (y.close - y.prev_close) * 100              # ^TNX is quoted in percent
        if _hit(bp, cfg["us10y_bp"]):
            out.append(Trigger("us10y", f"美國 10 年期公債殖利率 {bp:+.0f}bp（{y.prev_close:.2f}% → {y.close:.2f}%）"))
    if "BZ=F" in q and _hit(q["BZ=F"].chg_pct, cfg["brent_abs"]):
        out.append(Trigger("brent", f"{NAMES['BZ=F']} {q['BZ=F'].chg_pct:+.2%}"))
    if fresh:
        out += [Trigger("event", f"{e['label']}（美國 {e['date']}）") for e in events
                if date.fromisoformat(str(e["date"])) == expected_us]
    if last.get("version") != "llm":
        out.append(Trigger("program_only", "前一晚只交出程式版"))
    if is_day1:
        out.append(Trigger("day1", "第一天"))
    return out


def after_hours_triggers(ext: dict[str, ExtendedQuote], expected_us: date, now: datetime, cfg: dict) -> list[Trigger]:
    """NVDA or the TSMC ADR far from its close in the after-hours trading of the session the morning expects, on a
    fresh bar (11/13 design; 11/12: NVDA −8.6% from 05:55, after the 05:30 round had sent at 05:33). Monday mornings
    have none: Friday's after hours ended Saturday 09:00."""
    out = []
    for sym, key in (("NVDA", "nvda_ah_abs"), ("TSM", "tsm_ah_abs")):
        q = ext.get(sym)
        if (q is None or q.close_day != expected_us or not q.close
                or now - q.at > timedelta(minutes=cfg["ah_max_age_min"])):
            continue
        chg = q.last / q.close - 1
        if _hit(chg, cfg[key]):
            out.append(Trigger(f"{sym.lower()}_ah", f"{NAMES[sym]}盤後 {chg:+.2%}（美股收盤 {q.close:.2f} → "
                                                    f"{q.last:.2f}，{q.at:%H:%M}）"))
    return out


def _logic(dplan: str | None) -> str | None:
    try:
        return json.loads(Path(dplan).read_text(encoding="utf-8"))["market_view"]["logic"]
    except Exception:
        return None


def previous_summary(rec: dict) -> str:
    """Section 8 of the morning packet: the version standing for this trade date."""
    w = rec.get("final_weights") or {}
    when = "清晨" if rec.get("mode") == "final" else "前一晚"
    lines = [f"- {when}送出的是 {VERSION_ZH.get(rec.get('version'), rec.get('version'))}：盤勢 {rec.get('regime_used')}，"
             f"預估現金 {rec.get('est_cash', 0):.1%}，持股 {len(w)} 檔",
             "- 最終組合：" + "、".join(f"{c} {x:.2%}" for c, x in sorted(w.items()))]
    logic = _logic(rec.get("dplan"))
    if logic:
        lines.append(f"- 當時的判斷：{logic}")
    return "\n".join(lines)
