"""Offline end-to-end tests of the program-version daily run: every fetcher is replaced by a fixture."""
import json
from dataclasses import replace
from types import SimpleNamespace
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import agent.run_daily as rd
from agent.config import load_paths, load_rules
from agent.features.history import History
from agent.ingest.datapack import load_datapack
from agent.ingest.flows import InstFlow
from agent.ingest.market import MarketDay
from agent.ingest.quotes import DailyQuote
from agent.ingest.snapshots import save_snapshot
from agent.risk.gate import GateError
from agent.journal import load_journal
from agent.timeutil import TPE
from agent.universe import load_universe
from tests.dplan_helpers import custom_pack
from tests.world_helpers import (FIX, NOW, UNI, business_days, fixture_fetchers, make_world, run_day1,
                                 write_day2_pack, write_pack)

@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    sent = []
    monkeypatch.setattr(rd, "notify", lambda title, message, level="info": sent.append((level, title, message)))
    monkeypatch.setattr(rd, "_announced", set())
    return sent


def test_day1_offline_produces_valid_dplan(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    out = rd.run_prelim(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW)
    assert out.status == "ok" and out.issues == [], out.issues
    doc = json.loads(out.dplan_path.read_text(encoding="utf-8"))
    assert 21 <= len(doc["decisions"]) <= 24 and doc["agent_metadata"]["model_provider"] == "other"
    assert (paths.outbox_dir / out.dplan_path.name).exists()
    lo, hi = doc["market_view"]["posture"]["target_cash_pct_range"]
    assert 0.08 < (lo + hi) / 2 < 0.17                     # 沒有跳空估計：現金約 12%


def test_regular_day_offline(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {"2049": (10_000, 339.5)})     # 2049 不在 150 檔（規格書 §3.1 的範例）
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    assert out.status == "ok" and out.issues == [], (out.issues, out.notes)
    doc = json.loads(out.dplan_path.read_text(encoding="utf-8"))
    pack = load_datapack(paths.inbox_dir / "DataPack_210_2026-10-28.json")
    covered = {d["ticker"] for d in doc["decisions"]} | {n["ticker"] for n in doc["no_trade_decisions"]}
    assert {h.code for h in pack.holdings} <= covered
    assert {d["ticker"]: d["action"] for d in doc["decisions"]}["2049"] == "SELL_ALL"
    young = load_journal(paths.memory_dir)[0]["holdings"]                  # 只持有 1 天：論點失效以外不能減碼
    after = load_journal(paths.memory_dir)[-1]["holdings"]
    from agent.day import prepare_day
    broken = prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW).ctx.thesis_broken
    assert all(after.get(c, 0) >= n for c, n in young.items() if c not in broken)


def test_waiting_settlement_writes_nothing(tmp_path, quiet):     # Review Focus 1
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 27), {}, date(2026, 10, 27))
    write_pack(tmp_path, "spec_3_2b.json", team_id="TEAM_11291")
    out = rd.run_prelim(date(2026, 10, 29), paths, fixture_fetchers(frame, taiex), NOW)
    assert out.status == "waiting_settlement" and not any(paths.outbox_dir.iterdir())
    assert quiet and quiet[-1][0] == "warning"


def test_waiting_datapack(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 27), {}, date(2026, 10, 27))
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    assert out.status == "waiting_datapack"


def test_revenue_source_down_still_ok(tmp_path):              # Review Focus 4
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    out = rd.run_prelim(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex, fail={"revenue", "flows"}), NOW)
    assert out.status == "ok" and any("營收" in n for n in out.notes) and any("法人" in n for n in out.notes)


def test_flows_missing_on_the_as_of_day_raise_an_alert(tmp_path):
    from agent.day import prepare_day
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    day = prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex, fail={"flows"}), NOW)
    assert any(t == "法人資料缺漏" and "2026-10-22" in m for t, m, _ in day.alerts)
    day = prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW)
    assert not any(t == "法人資料缺漏" for t, _, _ in day.alerts)


def test_a_rerun_keeps_the_sox_close_first_written_and_the_morning_sees_the_newer_one(tmp_path):
    # a later run of the same as-of day saw a newer US close and wrote it over the day's (10/22 got 10/26's SOX)
    from agent.day import prepare_day
    from agent.ingest.intl import IntlQuote
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    first = float(pd.read_csv(paths.history_dir / "market_panel.csv", index_col=0)["SOX"].iloc[-1])
    newer = {"^SOX": IntlQuote("^SOX", date(2026, 10, 26), first * 1.1, first * 1.05, 0.0476)}
    evening = prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex, intl=newer), NOW)
    assert evening.panel.loc[date(2026, 10, 22), "SOX"] == first
    morning = prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex, intl=newer), NOW, mode="final")
    assert morning.panel.loc[date(2026, 10, 22), "SOX"] == first * 1.1


def test_stale_etf_data_no_new_names(tmp_path):               # Review Focus 4
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 1))           # 第一天照常產出，只發警告
    write_day2_pack(tmp_path, paths, frame, {})
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    doc = json.loads(out.dplan_path.read_text(encoding="utf-8"))
    assert out.status == "ok" and not [d for d in doc["decisions"] if d["action"] == "BUY"]


def test_main_dry_run_leaves_production_folders_alone(tmp_path, monkeypatch):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    monkeypatch.setattr(rd, "default_fetchers", lambda p: fixture_fetchers(frame, taiex))
    pack = Path(__file__).parent / "fixtures" / "run" / "day1_TEAM_11291.json"
    assert rd.main(["--mode", "prelim", "--trade-date", "2026-10-27", "--datapack", str(pack), "--dry-run"]) == 0
    assert not any(paths.outbox_dir.iterdir()) and not (paths.memory_dir / "journal.jsonl").exists()
    assert not list(paths.inbox_dir.glob("DataPack_*.json"))
    assert list((paths.runs_dir / "dryrun").rglob("D-Plan_TEAM_11291_2026-10-27.json"))
    log = next((paths.runs_dir / "dryrun").rglob("runs.log")).read_text(encoding="utf-8")
    assert '"status": "ok"' in log and '"mode": "prelim"' in log


def test_quotes_down_falls_back_to_history_that_has_the_day(tmp_path):   # Review Focus 4
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    out = rd.run_prelim(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex, fail={"quotes"}), NOW)
    assert out.status == "ok" and any("收盤價" in n for n in out.notes)


def test_waiting_is_announced_once(tmp_path, quiet):        # 每 10 分鐘重試，只通知一次
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 27), {}, date(2026, 10, 27))
    for _ in range(3):
        rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    assert len([n for n in quiet if n[1] == "等待資料包"]) == 1


def test_check_looks_for_todays_file(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    (paths.outbox_dir / "D-Plan_TEAM_11291_2026-10-26.json").write_text("{}", encoding="utf-8")
    assert rd.run_check(paths, date(2026, 10, 27)).status == "failed" and quiet[-1][0] == "error"
    (paths.outbox_dir / "D-Plan_TEAM_11291_2026-10-27.json").write_text("{}", encoding="utf-8")
    assert rd.run_check(paths, date(2026, 10, 27)).status == "ok"


def test_tradable_prices_skip_suspended_and_null_pack_closes(tmp_path):    # Review Focus 2
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 27), {}, date(2026, 10, 27))
    h = History.load(paths.history_dir / "prices")
    h.close.at[date(2026, 10, 27), "2330"] = float("nan")              # no quote on the as-of day: suspended
    dp = custom_pack(1e8, {"2317": (1000, 200.0), "2049": (1000, 339.5), "2454": (1000, 1000.0)})
    dp = replace(dp, holdings=tuple(replace(x, close_price=None) if x.code == "2454" else x for x in dp.holdings))
    feats = {c: SimpleNamespace(prev_close=float(frame.at[date(2026, 10, 27), c])) for c in UNI}
    px = rd.tradable_prices(feats, dp, h, date(2026, 10, 27), UNI)
    assert "2330" not in px and "2454" not in px and px["2049"] == 339.5 and "2317" in px


def test_cached_flows_are_still_cited(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    off, at = Path(__file__).parent / "fixtures" / "official", datetime(2026, 10, 22, 18, 30, tzinfo=TPE)
    save_snapshot(paths.snapshots_dir, "twse.t86.20261022", "https://www.twse.com.tw/T86", "twse", at,
                  (off / "t86_20261022.json").read_bytes())
    save_snapshot(paths.snapshots_dir, "tpex.insti.20261022", "https://www.tpex.org.tw/insti", "tpex", at,
                  (off / "tpex_insti_20261022.json").read_bytes())
    snaps, notes = [], []
    flows = rd._flows(paths, [date(2026, 10, 22)], fixture_fetchers(frame, taiex, fail={"flows"}), notes, snaps)
    assert flows and {s.key for s in snaps} == {"twse.t86.20261022", "tpex.insti.20261022"}


def test_every_regime_failing_sends_the_hold_version(tmp_path, quiet, monkeypatch):   # 設計：程式版必定合規
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {"2049": (10_000, 339.5)})
    monkeypatch.setattr("agent.day.run_gate", lambda g, t: [GateError("E_TEST", "x", 0, "", "fixture")])
    out = rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    assert out.status == "ok" and out.issues == [] and any("續抱" in n for n in out.notes)
    doc = json.loads(out.dplan_path.read_text(encoding="utf-8"))
    assert [d["ticker"] for d in doc["decisions"]] == ["2049"]           # only the compliance sale
    assert (paths.outbox_dir / out.dplan_path.name).exists() and any(n[0] == "warning" for n in quiet)


def test_prelim_without_a_date_takes_only_a_pack_for_a_later_day(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 27), {}, date(2026, 10, 27))
    write_pack(tmp_path, "spec_3_1.json", team_id="TEAM_11291")                       # trade_date 10/28
    evening_of_28 = datetime(2026, 10, 28, 19, 35, tzinfo=TPE)
    assert rd.run_prelim(None, paths, fixture_fetchers(frame, taiex), evening_of_28).status == "waiting_datapack"


def test_main_follows_the_pack_not_the_calendar(tmp_path, monkeypatch):    # 設計：窗口開著就送，不用自己的行事曆
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    monkeypatch.setattr(rd, "default_fetchers", lambda p: fixture_fetchers(frame, taiex))
    monkeypatch.setattr(rd, "now_tpe", lambda: datetime(2026, 10, 25, 19, 30, tzinfo=TPE))   # 10/26 is a holiday
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    assert rd.main(["--mode", "prelim", "--dry-run"]) == 0
    assert list((paths.runs_dir / "dryrun").rglob("D-Plan_TEAM_11291_2026-10-27.json"))


def test_main_runs_the_saturday_review(tmp_path, monkeypatch):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    calls = []

    def review(p, fetchers, now, portal=None):
        calls.append((p, portal))
        return rd.RunOutcome("ok", None, [], [], date(2026, 11, 2))

    monkeypatch.setattr(rd, "run_review", review)
    assert rd.main(["--mode", "review", "--no-portal"]) == 0 and calls == [(paths, None)]
    assert not (paths.data_dir / "run.lock").exists()


def test_check_is_quiet_on_a_day_without_trading_or_a_pack(tmp_path, quiet):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    assert rd.run_check(paths, date(2026, 10, 26)).status == "ok" and not quiet


def test_prelim_retries_after_an_error(tmp_path, monkeypatch):       # 19:30 資料源暫時掛掉，10 分鐘後重試
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    monkeypatch.setattr(rd, "load_paths", lambda: paths)
    monkeypatch.setattr(rd._time, "sleep", lambda s: None)
    monkeypatch.setattr(rd, "now_tpe", lambda: datetime(2026, 10, 26, 19, 30, tzinfo=TPE))
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("TWSE is down (fixture)")
        return rd.RunOutcome("ok", None, [], [])

    monkeypatch.setattr(rd, "run_prelim", flaky)
    assert rd.main(["--mode", "prelim"]) == 0 and len(calls) == 2
