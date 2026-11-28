"""The morning round at 07:30 with the after-hours quotes (docs/superpowers/specs/2026-11-13-morning-recheck-design.md,
the user's 11/12 choice: the morning moves from 05:30 to 07:30, the checks to 08:15 and 08:40)."""
import json
import re
from datetime import date, datetime, timedelta, timezone

import agent.run_daily as rd
from agent.config import REPO_ROOT, load_strategy
from agent.day import _read_panel, prepare_day
from agent.ingest.intl import ExtendedQuote, IntlQuote, extended_quote_from_chart
from agent.ingest.news import parse_theme_rss, theme_facts
from agent.ingest.snapshots import save_snapshot
from agent.journal import load_journal
from agent.morning import after_hours_triggers
from agent.timeutil import TPE
from tests.llm_helpers import FakeRunner, decision_for, ok
from tests.world_helpers import NOW, FakeFlowPortal, fixture_fetchers, run_day1, write_day2_pack

S = load_strategy()
CFG = S["morning_triggers"]
US_DAY = date(2026, 10, 27)
AT_0730 = datetime(2026, 10, 28, 7, 30, tzinfo=TPE)


def _ts(d: datetime) -> int:
    return int(d.timestamp())


def _chart(regular: float, regular_at: datetime, bars: list[tuple[datetime, float]]) -> bytes:
    return json.dumps({"chart": {"result": [{
        "meta": {"symbol": "NVDA", "regularMarketPrice": regular, "regularMarketTime": _ts(regular_at),
                 "gmtoffset": -18000},
        "timestamp": [_ts(t) for t, _ in bars],
        "indicators": {"quote": [{"close": [c for _, c in bars]}]}}]}}).encode()


def eq(symbol: str, chg: float, at: datetime = AT_0730 - timedelta(minutes=5), day: date = US_DAY) -> ExtendedQuote:
    return ExtendedQuote(symbol, 100.0, day, 100.0 * (1 + chg), at)


# --- the schedule ---------------------------------------------------------------------------------------------------

def test_the_morning_runs_at_0730_and_the_checks_at_0815_and_0840():
    ps = (REPO_ROOT / "scripts" / "register_tasks.ps1").read_text(encoding="utf-8")
    final = re.search(r'"ETF-Agent-Final".*?-At "(\d\d:\d\d)"', ps, re.S).group(1)
    check = re.search(r'"ETF-Agent-Check" "check" @\((.*?)\)\) ', ps, re.S).group(1)
    assert final == "07:30" and re.findall(r'-At "(\d\d:\d\d)"', check) == ["08:15", "08:40"]
    assert S["morning"]["ready_until"] == "08:00" and S["morning"]["last_submit"] == "08:38"   # the 08:40 check follows


# --- the after-hours quote ------------------------------------------------------------------------------------------

def test_the_extended_quote_reads_the_regular_close_and_the_last_after_hours_trade():
    """11/12: NVDA closed 173.73 on 11/11 (16:00 New York = 05:00 Taipei) and traded 158.80 at 06:25 Taipei."""
    close_at = datetime(2026, 11, 11, 21, 0, tzinfo=timezone.utc)
    bars = [(datetime(2026, 11, 11, 20, 55, tzinfo=timezone.utc), 173.7),
            (datetime(2026, 11, 11, 21, 50, tzinfo=timezone.utc), 174.58),
            (datetime(2026, 11, 11, 22, 25, tzinfo=timezone.utc), 158.8),
            (datetime(2026, 11, 11, 22, 30, tzinfo=timezone.utc), None)]
    q = extended_quote_from_chart(_chart(173.73, close_at, bars), "NVDA")
    assert q == ExtendedQuote("NVDA", 173.73, date(2026, 11, 11), 158.8, datetime(2026, 11, 12, 6, 25, tzinfo=TPE))


def test_no_trade_after_the_close_leaves_the_close():
    close_at = datetime(2026, 11, 11, 21, 0, tzinfo=timezone.utc)
    q = extended_quote_from_chart(_chart(173.73, close_at, [(close_at - timedelta(minutes=5), 173.7)]), "NVDA")
    assert q.last == 173.73 and q.at == close_at.astimezone(TPE)


def test_an_empty_chart_has_no_quote():
    assert extended_quote_from_chart(b'{"chart": {"result": null}}', "NVDA") is None


# --- the triggers ---------------------------------------------------------------------------------------------------

def test_a_big_after_hours_move_triggers():
    got = after_hours_triggers({"NVDA": eq("NVDA", -0.084), "TSM": eq("TSM", 0.032)}, US_DAY, AT_0730, CFG)
    assert [t.kind for t in got] == ["nvda_ah", "tsm_ah"]
    assert got[0].detail == "輝達盤後 -8.40%（美股收盤 100.00 → 91.60，07:25）"


def test_a_small_move_does_not_trigger():
    assert after_hours_triggers({"NVDA": eq("NVDA", -0.03), "TSM": eq("TSM", 0.02)}, US_DAY, AT_0730, CFG) == []


def test_a_stale_quote_or_an_old_session_does_not_trigger():
    """Monday 07:30 is Sunday evening in New York: the last bar is Friday's after hours, hours old."""
    stale = {"NVDA": eq("NVDA", -0.09, at=AT_0730 - timedelta(minutes=CFG["ah_max_age_min"] + 1))}
    assert after_hours_triggers(stale, US_DAY, AT_0730, CFG) == []
    old = {"NVDA": eq("NVDA", -0.09, day=US_DAY - timedelta(days=1))}
    assert after_hours_triggers(old, US_DAY, AT_0730, CFG) == []


# --- theme news -----------------------------------------------------------------------------------------------------

def _rss(items: list[tuple[str, datetime]]) -> bytes:
    body = "".join(f"<item><title>{t} - 某報</title><source>某報</source>"
                   f"<pubDate>{d.astimezone(timezone.utc):%a, %d %b %Y %H:%M:%S GMT}</pubDate></item>" for t, d in items)
    return f"<rss><channel>{body}</channel></rss>".encode()


def test_theme_news_keeps_recent_headlines_that_name_the_theme():
    now = datetime(2026, 11, 12, 7, 30, tzinfo=TPE)
    body = _rss([("黃仁勳爆第二起婚外情 輝達盤後重挫", now - timedelta(hours=1)),
                 ("輝達財報前瞻", now - timedelta(hours=20)),
                 ("央行理監事會", now - timedelta(hours=1))])
    heads = parse_theme_rss(body, "nvidia", ("輝達", "黃仁勳", "NVIDIA", "Nvidia"), now, hours=12)
    assert [h.title for h in heads] == ["黃仁勳爆第二起婚外情 輝達盤後重挫"]
    f = theme_facts({"nvidia": heads})["news.theme.nvidia"]
    assert f.statement.startswith("輝達相關（近 12 小時）新聞標題：「黃仁勳爆第二起婚外情 輝達盤後重挫」（某報 11/12 06:30）")
    assert f.source_keys == ("news.google.theme.nvidia",)


def test_the_packet_carries_theme_news(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    head = parse_theme_rss(_rss([("輝達盤後重挫", NOW - timedelta(hours=1))]), "nvidia", ("輝達",), NOW, hours=12)
    fetchers = fixture_fetchers(frame, taiex)
    fetchers.theme_news = lambda store, now: ({"nvidia": head}, [save_snapshot(
        store, "news.google.theme.nvidia", "https://fixture.test/theme", "media", now, b"<rss/>")])
    day = prepare_day(date(2026, 10, 28), paths, fetchers, NOW)
    assert "news.theme.nvidia" in day.facts


# --- the 07:30 morning round ----------------------------------------------------------------------------------------

def _evening_world(tmp_path):
    """10/28: last night's LLM version went out."""
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    decision = decision_for(prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW))
    rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, runner=FakeRunner([ok(decision)]),
                  llm=True)
    return paths, frame, taiex


def _quiet(paths, sox_chg=0.0):
    sox = float(_read_panel(paths.history_dir / "market_panel.csv")["SOX"].dropna().iloc[-1])
    q = {s: IntlQuote(s, US_DAY, 100.0, 100.0, 0.0) for s in ("TSM", "^TNX", "BZ=F")}
    return q | {"^SOX": IntlQuote("^SOX", US_DAY, sox * (1 + sox_chg), sox, sox_chg)}


def _fetchers(paths, frame, taiex, ext, sox_chg=0.0):
    """`ext`: the after-hours quotes, returned with their snapshots as `fetch_extended` does; or a fetcher."""
    def extended(symbols, store, now):
        return dict(ext), [save_snapshot(store, f"vendor.yahoo_ext.{s}", f"https://fixture.test/ext/{s}", "vendor", now,
                                         b"{}") for s in ext]
    f = fixture_fetchers(frame, taiex, intl=_quiet(paths, sox_chg))
    f.extended = ext if callable(ext) else extended
    return f


def test_a_big_after_hours_move_reruns_the_llm_at_0730(tmp_path):
    paths, frame, taiex = _evening_world(tmp_path)
    fetchers = _fetchers(paths, frame, taiex, {"NVDA": eq("NVDA", -0.084)})
    runner = FakeRunner([ok(decision_for(prepare_day(date(2026, 10, 28), paths, fetchers, AT_0730, mode="final")))])
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, AT_0730, portal=portal, runner=runner,
                       sleep_fn=lambda s: None, llm=True)
    rec = load_journal(paths.memory_dir)[-1]
    assert out.status == "ok" and len(portal.submitted) == 1, (out.issues, out.notes)
    assert rec["mode"] == "final" and rec["version"] == "llm" and [t["kind"] for t in rec["triggers"]] == ["nvda_ah"]
    assert "- 清晨觸發：輝達盤後 -8.40%（美股收盤 100.00 → 91.60，07:25）" in runner.calls[0]["user_input"]


def test_a_quiet_after_hours_keeps_last_night(tmp_path):
    paths, frame, taiex = _evening_world(tmp_path)
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_final(date(2026, 10, 28), paths, _fetchers(paths, frame, taiex, {"NVDA": eq("NVDA", -0.02)}), AT_0730,
                       portal=portal, runner=FakeRunner([]), sleep_fn=lambda s: None, llm=True)
    rec = load_journal(paths.memory_dir)[-1]
    assert out.dplan_path is None and portal.submitted == [] and rec["status"] == "kept"
    assert rec["after_hours"]["NVDA"]["last"] == 98.0


def test_after_hours_quotes_down_leave_the_other_triggers(tmp_path):
    paths, frame, taiex = _evening_world(tmp_path)

    def down(symbols, store, now):
        raise ConnectionError("yahoo down (test)")
    fetchers = _fetchers(paths, frame, taiex, down, sox_chg=-0.04)
    runner = FakeRunner([ok(decision_for(prepare_day(date(2026, 10, 28), paths, fetchers, AT_0730, mode="final")))])
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, AT_0730, portal=portal, runner=runner,
                       sleep_fn=lambda s: None, llm=True)
    rec = load_journal(paths.memory_dir)[-1]
    assert len(portal.submitted) == 1 and [t["kind"] for t in rec["triggers"]] == ["sox"]
    assert any("盤後報價抓不到" in n for n in out.notes)


def test_no_submission_after_0838(tmp_path, quiet_notifications):
    """11/14 review #1: a version sent after 08:38 would have no check round after it."""
    paths, frame, taiex = _evening_world(tmp_path)
    late = datetime(2026, 10, 28, 8, 39, tzinfo=TPE)
    fetchers = _fetchers(paths, frame, taiex, {}, sox_chg=-0.04)
    before = {p.name: p.read_bytes() for p in paths.outbox_dir.iterdir()}
    runner = FakeRunner([ok(decision_for(prepare_day(date(2026, 10, 28), paths, fetchers, late, mode="final")))])
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_final(date(2026, 10, 28), paths, fetchers, late, portal=portal, runner=runner,
                       sleep_fn=lambda s: None, llm=True)
    assert out.dplan_path is None and portal.submitted == []
    assert {p.name: p.read_bytes() for p in paths.outbox_dir.iterdir()} == before
    assert any(title.startswith("清晨版太晚") for _, title, _ in quiet_notifications)
