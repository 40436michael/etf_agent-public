"""Daily run.  python -m agent.run_daily --mode prelim|final|check

prelim (19:30): DataPack → today's data and snapshots → features → regime → three baselines → gate →
facts and narratives → program D-Plan → outbox and portal → LLM version, which replaces it only after the gate
→ journal → notification.
final (07:30 from 11/13, before 05:30): day 1 re-sizes its cash; then wait for the overnight US close and, only when
a trigger fires (design §6.7, and NVDA or the TSMC ADR after hours), ask Claude for an incremental tilt that replaces
last night's version; nothing is sent after 08:38, so the 08:40 check sees it.
check (08:15, 08:40 from 11/13, before 07:30, 08:15): ask the portal whether today's D-Plan went in, and resubmit the outbox file if not; when it
did, compare the orders the platform lists (每日數據 → 當日委託) with the outbox file and resubmit it if they differ.
"""
import argparse
import json
import shutil
import sys
import time as _time
import traceback
from dataclasses import asdict, replace
from datetime import date, datetime, time
from pathlib import Path

from agent import trace
from agent.config import Paths, load_llm, load_paths, load_portal, load_rules, load_strategy
from agent.dplan.templates import REGIME_ZH
from agent.day import (DayContext, Fetchers, RunOutcome, VersionResult, _flows, _read_panel,  # noqa: F401
                       default_fetchers, prepare_day, program_version, save_state, tradable_prices,
                       without_rebuild)
from agent.features.baselines import last_days
from agent.features.rank import rank_overlay
from agent.features.rebuild import REBUILD_FILE, load_rebuild_log, reserve
from agent.features.day1 import day1_invest_fraction, estimate_gap
from agent.features.facts import after_hours_fact, build_sources
from agent.ingest.datapack import find_latest_datapack, load_datapack
from agent.ingest.intl import AFTER_HOURS_SYMBOLS, TRIGGER_SYMBOLS, expected_us_session
from agent.journal import append_journal, load_journal
from agent.llm.claude_runner import run_structured
from agent.llm_stage import LlmOutcome, run_llm_version
from agent.memory import memory_summary
from agent.morning import Clock, after_hours_triggers, morning_triggers, previous_summary, wait_us_data
from agent.notify import notify
from agent.portal.api import SubmissionStatus, orders_diff
from agent.portal.flow import Portal, RealPortal
from agent.portal.session import SessionExpired
from agent.portal.upload import UploadResult
from agent.review import US_WEEK, daily_review, rank_line, review_notices, save_review, us_week_line
from agent.risk.simulate import derive_orders
from agent.timeutil import iso, now_tpe

EXIT = {"ok": 0, "waiting_settlement": 3, "waiting_datapack": 3, "failed": 2}
LOCK_WAIT = (20, 30)          # polls × seconds: another run (a dry run, the morning round) gets ten minutes to finish
LONG_HELD = "2000-01-01"
_announced: set[tuple] = set()


def journal_record(day: DayContext, v: VersionResult, baseline: VersionResult | None = None) -> dict:
    """One journal line for a produced version; `baseline` is the program version when another version was sent."""
    dp = day.dp
    current = dp.tradable_shares
    prev_since = next((r.get("holdings_since", {}) for r in reversed(day.journal) if r.get("status") == "ok"), {})
    since = {c: prev_since.get(c, LONG_HELD) if c in current else str(day.trade_date) for c in v.target_shares}
    lo, hi = v.doc["market_view"]["posture"]["target_cash_pct_range"]
    base = baseline or v
    return {"trade_date": str(day.trade_date), "mode": day.mode, "asof": str(day.asof), "status": v.status,
            "regime_suggested": day.regime.suggested, "regime_used": v.regime_used, "score": day.regime.score,
            "signals": day.regime.signals, "holdings": v.target_shares, "holdings_since": since,
            "aum": dp.account.aum, "nav": dp.account.nav_tradable, "est_cash": round((lo + hi) / 2, 4),
            "day1_f": round(day.day1[0], 4) if dp.is_day1 else None, "hold_version": v.version == "hold",
            "version": v.version, "baseline_weights": {c: round(w, 5) for c, w in base.target_weights.items()},
            "final_weights": {c: round(w, 5) for c, w in v.target_weights.items()},
            "rank": day.rank.as_record() if day.rank else None,
            "us_session": str(q.day) if (q := day.intl.get("^SOX")) else None,
            "night_session": str(day.txf.day) if day.txf else None,
            "dplan": str(v.path), "notes": day.notes, "issues": v.issues, "time": iso(day.now),
            "lag_rebuild": day.ctx.rebuild}


def submit_version(portal: Portal | None, path: Path, trade_date: date, run_dir: Path, rec: dict) -> UploadResult | None:
    """Upload (and, when allowed, submit) one version; every outcome is notified and kept in rec["submissions"]."""
    if portal is None:
        return None
    subs = rec.setdefault("submissions", [])
    if len(subs) >= load_portal()["max_submissions_per_round"]:
        rec.setdefault("notes", []).append("本輪送出次數已達上限，不再送出")
        return None
    entry = {"version": rec.get("version"), "file": path.name, "time": iso(now_tpe())}
    try:
        r = portal.submit(path, trade_date, run_dir / "portal")
    except SessionExpired as e:
        subs.append(entry | {"submitted": False, "error": f"SessionExpired: {e}"[:200]})
        notify("網站登入已過期", f"請執行 python -m agent.portal login，並手動上傳 {path}", "error")
        return None
    except Exception as e:
        subs.append(entry | {"submitted": False, "error": f"{type(e).__name__}: {e}"[:200]})
        notify("自動送出失敗", f"{type(e).__name__}: {e}"[:120] + f"；請手動上傳 {path}", "error")
        return None
    subs.append(entry | {"verdict": r.verdict, "submitted": r.submitted, "messages": list(r.messages[:5]),
                         "attempts_used": r.status_after.attempts_used if r.status_after else None})
    if r.submitted:
        notify("已自動送出", f"{path.name}（{rec.get('version')}）")
    elif r.verdict in ("severe", "rejected"):
        notify("平台檢核沒有通過", "; ".join(r.messages[:3])[:150] + f"；沒有送出，請檢查 {path}", "error")
    elif r.verdict == "skipped":
        notify("沒有送出", (r.messages[0] if r.messages else "") + f"；檔案在 {path}", "warning")
    else:
        notify("送出結果不明", f"{r.verdict}；請到平台確認，必要時手動上傳 {path}", "warning")
    return r


def _ranking(portal: Portal, paths: Paths) -> dict | None:
    """The portal's board for the rank rule, kept under runs/ranking/; a failure leaves the strategy as it is."""
    try:
        board = portal.ranking()
    except Exception as e:
        _announce_once(("ranking", now_tpe().date()), "排行榜讀不到", f"{type(e).__name__}: {e}"[:150] + "；名次規則維持原策略",
                       "warning")
        return None
    if board is not None:
        out = paths.runs_dir / "ranking"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{now_tpe():%Y%m%d-%H%M%S}.json").write_text(json.dumps(board, ensure_ascii=False, indent=1),
                                                            encoding="utf-8")
    return board


def _fills(portal: Portal, paths: Paths) -> None:
    """Every fill so far (the day's average price, fee and tax) kept as memory/fills.json for the reviews. Nothing else
    reads it, so a failure is only noted: the next run fetches the whole list again. Fills never disappear, so a
    shorter list than the one kept is a platform hiccup and the kept file stays."""
    path = paths.memory_dir / "fills.json"
    try:
        got = portal.trades()
        old = json.loads(path.read_text(encoding="utf-8"))["count"] if path.exists() else 0
        if len(got["rows"]) < old:
            raise ValueError(f"the portal lists {len(got['rows'])} fills, {old} are kept")
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(json.dumps({"fetched_at": iso(now_tpe()), "count": len(got["rows"])} | got, ensure_ascii=False,
                                   indent=1), encoding="utf-8")
        part.replace(path)
    except Exception as e:
        _announce_once(("fills", now_tpe().date()), "成交紀錄沒有更新", f"{type(e).__name__}: {e}"[:150] + "；下一輪再抓",
                       "info")


def _program_version(day: DayContext) -> tuple[DayContext, VersionResult]:
    """The program version; on the lag mode's rebuild day, if the rebuild version does not pass the gate and the
    self-check, an ordinary lag version is built and checked in full instead (11/3 offense §3.2), and the allowance
    stays unspent. Why the rebuild failed is kept: its gate log in gate_rebuild.json, the codes in the notes and an
    alert."""
    notes0, alerts0 = list(day.notes), list(day.alerts)
    v = program_version(day)
    if day.ctx.rebuild and (v.path is None or v.version != "program" or v.status != "ok"):
        codes = sorted({e["code"] for errs in v.gate_log.values() for e in errs}) if v.version != "program" else []
        why = "、".join(codes) or "; ".join(v.issues[:3]) or v.status
        gate = day.run_dir / "gate.json"
        if gate.exists():
            gate.replace(day.run_dir / "gate_rebuild.json")
        day = without_rebuild(replace(day, notes=notes0, alerts=alerts0 + [
            ("落後模式重建沒有做", f"重建版本沒通過：{why}；額度保留，下一個交易日再試", "warning")]),
            f"重建版本沒通過閘門或自我檢查（{why}）")
        v = program_version(day)
    return day, v


def _rebuild_sent(paths: Paths, trade_date: date) -> bool:
    """The evening sent this trade date's rebuild version (its reservation is on disk)."""
    return any(r["kind"] == "reserve" and r["trade_date"] == str(trade_date) for r in load_rebuild_log(paths.memory_dir))


def _reserve_if_rebuild(day: DayContext, paths: Paths, version: str) -> None:
    """Written to disk before a rebuild version reaches the outbox or the portal: a run that dies after sending still
    leaves the record, so the allowance cannot be used twice."""
    if day.ctx.rebuild:
        reserve(paths.memory_dir, day.trade_date, now_tpe(), {"mode": day.mode, "version": version})


def _rebuild_notice(day: DayContext, v: VersionResult) -> str:
    """Turnover and cost of the rebuild version sent (bought plus sold at the closes the orders came from)."""
    cur, nav, R, px = day.dp.tradable_shares, day.dp.account.nav_tradable, day.rules, day.prev_close
    buys = sum(max(0, n - cur.get(c, 0)) * px.get(c, 0.0) for c, n in v.target_shares.items())
    sells = sum(max(0, n0 - v.target_shares.get(c, 0)) * px.get(c, 0.0) for c, n0 in cur.items())
    cost = R["fee_rate"] * (buys + sells) + R["sell_tax_rate"] * sells
    msg = (f"換手 {(buys + sells) / nav:.0%}（買 {buys / nav:.0%}、賣 {sells / nav:.0%}），"
           f"預估成本 {cost:,.0f} 元（{cost / nav:.2%}）")
    notes = day.baselines[v.regime_used].notes if v.regime_used in day.baselines else ()
    need = next((n for n in notes if n.startswith("rebuild: turnover")), "")
    fit = next((n for n in notes if n.startswith("rebuild scaled to fit")), None)
    if fit:                 # "… (m% of the move): done% of the need% needed, left% left for later days"
        done, _, _, move, *_ = fit.split(": ", 1)[1].split()
        left = fit.rsplit(", ", 1)[1].split()[0]
        msg += (f"；需要的換手（{move}）不含被動超限的減碼，一天放不進閘門的現金帶（最壞情況的交割與 25% 現金上限），"
                f"這次做 {done}，還差 {left}，之後每天補")
    elif any(n.startswith("rebuild scaled") for n in notes):
        msg += f"；需要的換手（{need.split()[2]}）超過上限，已縮到上限，還差的之後每天補"
    return msg


ORDERS_TITLE = "D-Plan 已上傳：委託明細"
VERSION_ZH = {"program": "程式版", "llm": "LLM 版", "hold": "續抱版"}


def _orders_notice(day: DayContext, v: VersionResult, label: str = "") -> str:
    """The orders of the version that went in, as the platform's 當日委託明細 lists them: by code, in lots (user 11/3)."""
    orders = sorted(derive_orders(v.target_shares, day.dp.tradable_shares), key=lambda o: o.ticker)
    head = (f"{day.trade_date} {label}{VERSION_ZH.get(v.version, v.version)}"
            f"（{REGIME_ZH.get(v.regime_used, v.regime_used)}），共 {len(orders)} 筆：")
    return "\n".join([head] + [" ".join(x for x in ("買進" if o.side == "BUY" else "賣出", o.ticker,
                                                     day.universe[o.ticker].name if o.ticker in day.universe else "",
                                                     f"{o.shares // 1000} 張") if x) for o in orders])


def llm_enabled(trade_date: date) -> bool:
    cfg = load_llm()
    start = cfg.get("enabled_from")
    return bool(cfg.get("enabled")) and (start is None or trade_date >= date.fromisoformat(str(start)))


def _memory(day: DayContext, paths: Paths, review: str | None = None) -> str:
    """The packet's memory section: the memory summary, then the daily and weekly reviews (computed here unless the
    run already has them)."""
    return memory_summary(day.journal, day.history, day.panel) + "\n\n" + (review or daily_review(day, paths))


def _llm_summary(out: LlmOutcome) -> dict:
    d = out.decision
    return {"status": out.status, "calls": out.calls, "tokens_in": out.tokens_in, "tokens_out": out.tokens_out,
            "model": out.model, "error_kind": out.error_kind, "overrides": len(d.overrides) if d else None,
            "regime": d.regime if d else None, "warnings": out.warnings[:10],
            "gate_codes": sorted({e.get("code") for errs in out.gate_log for e in errs if e.get("code")})}


def run_prelim(trade_date: date | None, paths: Paths, fetchers: Fetchers, now: datetime, mode: str = "prelim",
               gap_override: float | None = None, portal: Portal | None = None, runner=None,
               llm: bool | None = None) -> RunOutcome:
    trace.mark(mode, f"trade date {trade_date}")
    if portal is not None and mode == "prelim":
        trace.mark("download")
        try:
            portal.download(paths.inbox_dir)
        except Exception as e:                   # the inbox may already have it, or you download it by hand
            _announce_once(("download", trade_date), "資料包自動下載失敗",
                           f"{type(e).__name__}: {e}"[:120] + f"；請手動下載放進 {paths.inbox_dir}", "warning")
    if portal is not None and mode == "prelim":
        trace.mark("ranking")
    ranking = _ranking(portal, paths) if portal is not None and mode == "prelim" else None
    trace.mark("prepare")
    day = prepare_day(trade_date, paths, fetchers, now, mode, gap_override, ranking=ranking)
    if isinstance(day, RunOutcome):
        trace.mark("prepare", day.status)
        title = "等待資料包" if day.status == "waiting_datapack" else "等待結算"
        _announce_once((day.status, day.trade_date), title, day.notes[0], "warning")
        return day
    trace.mark("program")
    day, v = _program_version(day)
    for title, message, level in day.alerts:
        notify(title, message, level)
    save_state(day, paths)
    trace.mark("review")
    review = daily_review(day, paths)
    if mode == "prelim":                         # once an evening: a file to open and the lines in the notifications
        saved = save_review(review, paths.runs_dir, day.trade_date, day.asof)
        for title, message, level in review_notices(review, saved, day.asof):
            notify(title, message, level)
    if v.path is None:
        notify("程式版沒有通過閘門", v.issues[0], "error")
        append_journal(paths.memory_dir, {"trade_date": str(day.trade_date), "mode": mode, "status": "failed",
                                          "asof": str(day.asof), "time": iso(now), "gate": v.gate_log})
        return RunOutcome("failed", None, v.issues, day.notes)
    rec = journal_record(day, v)
    final_path, final_v = v.path, v
    if v.status == "ok":
        _reserve_if_rebuild(day, paths, v.version)
        shutil.copy2(v.path, paths.outbox_dir / v.path.name)
        trace.mark("submit", v.version)
        submit_version(portal, paths.outbox_dir / v.path.name, day.trade_date, day.run_dir, rec)
    use_llm = ((llm if llm is not None else llm_enabled(day.trade_date))
               and not last_days(day.trade_date, day.rules, day.strategy)         # no trade left for Claude to tilt
               and not day.ctx.rebuild)    # the rebuild's cash sits on the settlement buffer, far from Claude's range
    if use_llm and v.status == "ok":
        # The program version is already in the outbox (and sent); the LLM version only ever replaces it.
        trace.mark("llm")
        out = run_llm_version(day, v, runner=runner or run_structured,
                              memory=_memory(day, paths, review))
        summary = _llm_summary(out)
        if out.status == "ok":
            llm_rec = journal_record(day, out.version, baseline=v) | {"submissions": rec.get("submissions", []),
                                                                     "llm": summary}
            _reserve_if_rebuild(day, paths, "llm")
            shutil.copy2(out.version.path, paths.outbox_dir / out.version.path.name)
            trace.mark("submit", "llm")
            r = submit_version(portal, paths.outbox_dir / out.version.path.name, day.trade_date, day.run_dir, llm_rec)
            if r is not None and r.verdict in ("severe", "rejected"):
                shutil.copy2(v.path, paths.outbox_dir / v.path.name)
                rec = rec | {"submissions": llm_rec["submissions"], "llm": summary | {"platform_verdict": r.verdict}}
                notify("LLM 版被平台擋下，維持程式版", "; ".join(r.messages[:2])[:150], "warning")
            else:
                rec, final_path, final_v = llm_rec, out.version.path, out.version
        else:
            rec["llm"] = summary
            notify("LLM 版沒有產生", f"{out.error_kind}，維持程式版", "warning")
    append_journal(paths.memory_dir, rec)
    sent = [s for s in rec.get("submissions", []) if s.get("submitted")]
    if sent and sent[-1].get("version") == rec["version"]:       # the version that stands went in
        notify(ORDERS_TITLE, _orders_notice(day, final_v))
    if day.ctx.rebuild and v.status == "ok":
        notify("落後模式重建", _rebuild_notice(day, final_v))
    if portal is not None and mode == "prelim":   # after the versions went in, and after the day's settlement
        trace.mark("fills")
        _fills(portal, paths)
    if v.issues:
        notify("D-Plan 沒有通過自我檢查", "; ".join(v.issues[:3]), "error")
    elif portal is None:
        notify("D-Plan 已產生，請上傳",
               f"{final_path.name}（{rec['version']}，{rec['regime_used']}）在 {paths.outbox_dir}")
    return RunOutcome(v.status, final_path, v.issues, day.notes)


def run_review(paths: Paths, fetchers: Fetchers, now: datetime, portal: Portal | None = None) -> RunOutcome:
    """Saturday morning, after the US Friday close (design §5.8): the daily and weekly reviews a day before the Sunday
    evening run, plus where the board puts us and the US week. It builds the day the evening run will (so the same
    numbers) but makes no version: no D-Plan, no journal line, nothing submitted."""
    if portal is not None:
        try:
            portal.download(paths.inbox_dir)
        except Exception as e:                   # the inbox may already have it
            notify("資料包自動下載失敗", f"{type(e).__name__}: {e}"[:150] + "；週檢討改用 inbox 裡已有的資料包", "warning")
    ranking = _ranking(portal, paths) if portal is not None else None
    if portal is not None:                       # Friday's fills: no evening run reads them before the review
        _fills(portal, paths)
    day = prepare_day(None, paths, fetchers, now, "review", ranking=ranking)
    if isinstance(day, RunOutcome):
        notify("週檢討沒有產生", day.notes[0], "warning")
        return day
    try:
        us = fetchers.us_week([s for s, _ in US_WEEK], paths.snapshots_dir, now.date())
    except Exception:                            # the line says nothing could be fetched; the review still stands
        us = {}
    lines = [rank_line(day.rank, ranking, day.trade_date, day.strategy["rank_rule"]["group_cut"]), us_week_line(us)]
    text = daily_review(day, paths) + "".join("\n" + x for x in lines)
    saved = save_review(text, paths.runs_dir, day.trade_date, day.asof, weekly=True)
    week = [x for x in text.partition("\n\n")[2].splitlines() if x.startswith("- ")]
    notify("每週檢討", "\n".join(week) + (f"\n檔案：{saved}" if saved else ""), "info")
    return RunOutcome("ok", None, [], [f"週檢討：{saved}"], day.trade_date)


def _standing(journal: list[dict], trade_date: date) -> dict | None:
    """The version standing for a trade date: the last successful record that produced one."""
    return next((r for r in reversed(journal) if r.get("trade_date") == str(trade_date) and r.get("status") == "ok"
                 and r.get("final_weights") is not None), None)


def _asof(dp, paths: Paths) -> date:
    """The last trading day before the trade date: the DataPack's, else the market panel's."""
    return dp.as_of_date or max(d for d in _read_panel(paths.history_dir / "market_panel.csv").index
                                if d < dp.trade_date)


def _day1_rescale(dp, paths: Paths, fetchers: Fetchers, now: datetime, portal: Portal | None) -> list[str]:
    """Day 1 (Plan 1): re-size cash when a better gap estimate moves the invested fraction by more than a point.
    A mechanical fix, so only the program version is sent again."""
    S = load_strategy()
    asof = _asof(dp, paths)
    try:
        txf, _ = fetchers.txf(dp.trade_date, paths.snapshots_dir, asof)
        ftse, _ = fetchers.ftse(paths.snapshots_dir)
    except Exception as e:
        return [f"第一天的跳空估計抓不到：{type(e).__name__}: {e}"[:200]]
    gap = estimate_gap(ftse, asof, txf)
    f_new = day1_invest_fraction(gap, S["day1"])[0]
    last = _standing(load_journal(paths.memory_dir), dp.trade_date)
    if gap is None or (last and last.get("day1_f") and abs(f_new - last["day1_f"]) <= S["day1"]["rescale_threshold"]):
        return [f"第一天投入比例不需調整（gap={gap}）"]
    out = run_prelim(dp.trade_date, paths, fetchers, now, mode="final", gap_override=gap, portal=portal, llm=False)
    return [f"第一天投入比例改成 {f_new:.4f}（gap {gap:+.2%}），重送程式版：{out.status}"]


def _kept(paths: Paths, rec: dict, note: str) -> RunOutcome:
    """A morning that leaves the standing version in place, recorded for the trigger-rate statistics (§8)."""
    rec["notes"] = rec["notes"] + [note]
    append_journal(paths.memory_dir, rec)
    return RunOutcome("ok", None, [], rec["notes"], date.fromisoformat(rec["trade_date"]))


def run_final(trade_date: date | None, paths: Paths, fetchers: Fetchers, now: datetime, portal: Portal | None = None,
              runner=None, sleep_fn=_time.sleep, llm: bool | None = None) -> RunOutcome:
    """The morning round (design §5.1, §6.7). Whatever fails, the standing version stays: the morning never sends
    the program version again. If nothing went out last night, the evening round runs now instead."""
    pack_path = find_latest_datapack(paths.inbox_dir, trade_date)
    if (pack_path is None and portal is not None and trade_date is not None
            and trade_date in {date.fromisoformat(str(d)) for d in load_rules()["trading_days"]}
            and _standing(load_journal(paths.memory_dir), trade_date) is None):
        # last night never got the DataPack (the site down, a session expired) and sent nothing: the evening round
        # downloads it and runs now, before the 08:55 deadline
        return run_prelim(trade_date, paths, fetchers, now, portal=portal, runner=runner, llm=llm)
    if pack_path is None:
        return RunOutcome("ok", None, [], [f"沒有 {trade_date} 的資料包，清晨輪不用調整"])
    dp = load_datapack(pack_path)
    if _standing(load_journal(paths.memory_dir), dp.trade_date) is None:
        return run_prelim(dp.trade_date, paths, fetchers, now, portal=portal, runner=runner, llm=llm)
    notes = _day1_rescale(dp, paths, fetchers, now, portal) if dp.is_day1 else []
    S, R = load_strategy(), load_rules()
    standing_mode = (_standing(load_journal(paths.memory_dir), dp.trade_date).get("rank") or {}).get("mode")
    if last_days(dp.trade_date, R, rank_overlay(S, standing_mode or "off")):     # the lag mode trades on 11/25–26
        return RunOutcome("ok", None, [], notes + [f"最後 {S['last_days_no_rebalance']} 個交易日只做合規性交易，清晨輪不判斷觸發"],
                          dp.trade_date)
    if not (llm if llm is not None else llm_enabled(dp.trade_date)):
        return RunOutcome("ok", None, [], notes + ["LLM 版還沒啟用，清晨輪不判斷觸發"], dp.trade_date)
    expected = expected_us_session(dp.trade_date, [date.fromisoformat(str(d)) for d in R["us_holidays"]])
    clock = Clock(now, sleep_fn, now_tpe)
    trace.mark("us data", f"expected {expected}")
    quotes, ready = wait_us_data(lambda: fetchers.intl(TRIGGER_SYMBOLS, paths.snapshots_dir, now.date())[0],
                                 expected, clock.now, clock.sleep, time.fromisoformat(str(S["morning"]["ready_until"])),
                                 S["morning"]["poll_s"])
    last = _standing(load_journal(paths.memory_dir), dp.trade_date)       # day 1's re-sizing may have replaced it
    rec = {"trade_date": str(dp.trade_date), "mode": "final", "status": "kept", "expected_us": str(expected),
           "ready": ready, "triggers": [], "time": iso(now), "notes": notes}
    if not ready:
        return _kept(paths, rec, "隔夜資料未就緒，不觸發")
    try:
        txf, _ = fetchers.txf(dp.trade_date, paths.snapshots_dir, _asof(dp, paths))
    except Exception as e:
        txf = None
        notes.append(f"期貨夜盤抓不到：{type(e).__name__}: {e}"[:200])
    triggers = morning_triggers(quotes, txf, expected, S.get("morning_events") or [], last, dp.is_day1,
                                S["morning_triggers"])
    try:                                                 # 11/13 design: the after-hours trading since the close
        ext, ext_snaps = fetchers.extended(AFTER_HOURS_SYMBOLS, paths.snapshots_dir, clock.now())
    except Exception as e:
        ext, ext_snaps = {}, []
        notes.append(f"盤後報價抓不到：{type(e).__name__}: {e}"[:200])
    triggers += after_hours_triggers(ext, expected, clock.now(), S["morning_triggers"])
    rec["triggers"] = [asdict(t) for t in triggers]
    trace.mark("triggers", ", ".join(t.kind for t in triggers) or "none")
    rec["after_hours"] = {s: {"close": q.close, "last": q.last, "at": iso(q.at)} for s, q in ext.items()}
    if not triggers:
        return _kept(paths, rec, "沒有觸發，前一晚的版本就是正式版")
    trace.mark("prepare")
    day = prepare_day(dp.trade_date, paths, fetchers, clock.now(), mode="final",
                      rank_mode=(last.get("rank") or {}).get("mode"))
    if isinstance(day, RunOutcome):
        return _kept(paths, rec, day.notes[0])
    if day.ctx.rebuild:
        if _rebuild_sent(paths, day.trade_date):   # 11/3 offense: Claude sits the rebuild day out, mornings included
            return _kept(paths, rec, "重建日不跑 LLM，維持前一晚的重建版本")
        day = without_rebuild(day, "前一晚的重建版本沒有送出")     # an ordinary lag morning (review H)
    ah = after_hours_fact(ext, expected)
    src = build_sources(ext_snaps, day.dp, R).get("vendor.yahoo_ext")
    if ah is not None and src is not None:              # 11/14 review #2: Claude can cite the after-hours numbers
        day.facts[ah.key], day.sources[src.key] = ah, src
        day.snaps.extend(ext_snaps)
    prev_regime = last["regime_used"]
    if last.get("version") != "llm":
        budget_key, anchor = "prelim", None             # no LLM decision stands yet: make the whole one now
    elif day.regime.suggested == prev_regime:
        budget_key, anchor = "morning_same", last["final_weights"]
    else:
        budget_key, anchor = "morning_change", None
    trace.mark("llm", budget_key)
    out = run_llm_version(day, None, budget_key=budget_key, anchor_weights=anchor, allowed_extra=(prev_regime,),
                          previous=previous_summary(last), memory=_memory(day, paths),
                          triggers=tuple(t.detail for t in triggers), runner=runner or run_structured)
    summary = _llm_summary(out) | {"budget": budget_key}
    if out.status != "ok":
        notify("清晨版沒有產生", f"{out.error_kind}，維持前一晚的版本", "warning")
        return _kept(paths, rec | {"llm": summary}, f"LLM 版沒有產生（{out.error_kind}），維持前一晚的版本")
    v = out.version
    new = journal_record(day, v) | {"baseline_weights": last.get("baseline_weights"), "llm": summary,
                                    "triggers": rec["triggers"], "ready": True, "expected_us": str(expected)}
    if clock.now().time() > time.fromisoformat(str(S["morning"]["last_submit"])):     # the 08:55 deadline's margin
        notify("清晨版太晚，沒有送出", f"{v.path.name} 在 {day.run_dir}；維持前一晚的版本", "warning")
        return _kept(paths, rec | {"llm": summary}, "清晨版產生時已過最後送出時間，維持前一晚的版本")
    outbox = paths.outbox_dir / v.path.name
    _reserve_if_rebuild(day, paths, "llm")
    shutil.copy2(v.path, outbox)
    trace.mark("submit", "llm")
    r = submit_version(portal, outbox, day.trade_date, day.run_dir, new)
    if r is not None and r.verdict in ("severe", "rejected"):
        shutil.copy2(last["dplan"], outbox)
        notify("清晨版被平台擋下，維持前一晚的版本", "; ".join(r.messages[:2])[:150], "warning")
        return _kept(paths, rec | {"llm": summary | {"platform_verdict": r.verdict}, "submissions": new["submissions"]},
                     "清晨版被平台擋下，維持前一晚的版本")
    append_journal(paths.memory_dir, new)
    if r is not None and r.submitted:
        notify(ORDERS_TITLE, _orders_notice(day, v, "清晨 "))
    if day.ctx.rebuild:
        notify("落後模式重建", "清晨版：" + _rebuild_notice(day, v))
    if portal is None:
        notify("清晨版已產生，請上傳", f"{v.path.name}（{'、'.join(t.detail for t in triggers)}）在 {paths.outbox_dir}")
    return RunOutcome("ok", v.path, [], notes + day.notes, dp.trade_date)


def _listed_diff(portal: Portal, path: Path, trade_date: date) -> tuple[list[str] | None, str]:
    """How the orders the platform lists differ from the D-Plan file's; None and the reason when they cannot be
    compared."""
    try:
        listed = portal.orders()
        if listed.date != trade_date:
            return None, f"平台列的是 {listed.date} 的委託"
        return orders_diff(json.loads(path.read_text(encoding="utf-8")), listed), ""
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"[:150]


def _check_orders(paths: Paths, trade_date: date, portal: Portal, st: SubmissionStatus, path: Path,
                  note: str) -> RunOutcome:
    """Step ⑤ of the official guide (§4.3): the orders the platform lists must be the outbox file's. If they differ
    while the window is open, the file goes in again; the platform keeps the last submission."""
    diff, why = _listed_diff(portal, path, trade_date)
    if diff is None:
        notify("當日委託核對不了", f"{why}；請到平台「每日數據 → 當日委託」確認", "warning")
        return RunOutcome("ok", path, [], [note, f"當日委託核對不了：{why}"])
    if not diff:
        return RunOutcome("ok", path, [], [f"{note}，當日委託與 D-Plan 一致"])
    shown = "；".join(diff[:3])[:150]
    if not (st.window_open and st.trading_day == trade_date):
        notify("當日委託和 D-Plan 不一致", f"{shown}；窗口已關閉，請到平台確認", "error")
        return RunOutcome("failed", path, diff[:10], [note])
    notify("當日委託和 D-Plan 不一致", f"{shown}；重送 {path.name}", "error")
    rec = {"version": "resubmit", "submissions": []}
    r = submit_version(portal, path, trade_date, paths.runs_dir / str(trade_date) / "check", rec)
    _log_run(paths, {"mode": "check", "trade_date": trade_date, "orders_diff": diff[:10],
                     "submissions": rec["submissions"]})
    if r is None or not r.submitted:              # submit_version has already said why
        return RunOutcome("failed", path, diff[:10], [note, "當日委託不一致，重送沒有成功"])
    after, why = _listed_diff(portal, path, trade_date)
    if after == []:
        return RunOutcome("ok", path, [], [note, "當日委託原本不一致，重送後一致"])
    if after is None:                             # the resubmission itself went through
        notify("重送後當日委託核對不了", f"{why}；請到平台「每日數據 → 當日委託」確認", "warning")
        return RunOutcome("ok", path, [], [note, f"重送後當日委託核對不了：{why}"])
    notify("重送後當日委託還是不一致", "；".join(after[:3])[:150] + "；請到平台手動確認", "error")
    return RunOutcome("failed", path, after[:10], [note])


def run_check(paths: Paths, trade_date: date, portal: Portal | None = None) -> RunOutcome:
    """Make sure today's D-Plan was submitted: ask the portal, and resubmit the outbox file if the platform has
    nothing while the window is open (design §5.7); if it has one, check its listed orders against the outbox file.
    Without the portal, remind you to upload. Quiet on a day that has no DataPack and is not on the trading
    calendar; the calendar never decides whether to submit."""
    files = sorted(paths.outbox_dir.glob(f"D-Plan_*_{trade_date}.json"), key=lambda p: p.stat().st_mtime)
    if portal is not None:
        try:
            st = portal.status()
        except Exception as e:
            st = None
            notify("網站狀態讀不到", f"{type(e).__name__}: {e}"[:150] + "；請到平台確認今天已送出", "warning")
        if st is not None and st.dplan_status != "missing" and st.submitted_at is not None:
            note = f"平台顯示 {trade_date} 已送出（{st.dplan_status}）"
            if not files:
                return RunOutcome("ok", None, [], [note])
            return _check_orders(paths, trade_date, portal, st, files[-1], note)
        if st is not None and st.window_open and st.trading_day == trade_date:
            if not files:
                notify("沒有今天的 D-Plan", f"平台還沒收到，{paths.outbox_dir} 也沒有 {trade_date} 的檔案", "error")
                return RunOutcome("failed", None, [f"no D-Plan for {trade_date} in outbox"], [])
            rec = {"version": "resubmit", "submissions": []}
            r = submit_version(portal, files[-1], trade_date, paths.runs_dir / str(trade_date) / "check", rec)
            _log_run(paths, {"mode": "check", "trade_date": trade_date, "submissions": rec["submissions"]})
            ok = r is not None and r.submitted
            return RunOutcome("ok" if ok else "failed", files[-1], [] if ok else ["resubmission failed"], [])
    trading = {date.fromisoformat(str(d)) for d in load_rules()["trading_days"]}
    if not files and trade_date not in trading and find_latest_datapack(paths.inbox_dir, trade_date) is None:
        return RunOutcome("ok", None, [], [f"{trade_date} 沒有資料包，也不在交易日曆上"])
    if not files:
        notify("沒有今天的 D-Plan", f"{paths.outbox_dir} 沒有 {trade_date} 的檔案，請查看執行紀錄", "error")
        return RunOutcome("failed", None, [f"no D-Plan for {trade_date} in outbox"], [])
    notify("請確認已上傳並送出", f"{files[-1].name}；記得按「送出繳交」，08:55 截止")
    return RunOutcome("ok", files[-1], [], [])


def _locked(lock: Path) -> bool:
    """Held by a live run; a lock older than two hours was left by a run that died."""
    return lock.exists() and _time.time() - lock.stat().st_mtime < 2 * 3600


def _wait_unlocked(lock: Path, seconds: float) -> None:
    """A run waiting to retry lets the lock go, so a check round can ask the portal meanwhile (11/14 review #1: the
    07:30 morning sleeping 30 minutes held it, and the 08:15 check gave up after 10); it takes the lock back once a
    round that started in between has finished."""
    lock.unlink(missing_ok=True)
    _time.sleep(seconds)
    while _locked(lock):
        _time.sleep(LOCK_WAIT[1])
    lock.write_text(iso(now_tpe()), encoding="utf-8")


def _announce_once(key: tuple, title: str, message: str, level: str) -> None:
    """A waiting run re-checks every 10 minutes; say so once, not every time."""
    if key not in _announced:
        _announced.add(key)
        notify(title, message, level)


def _log_run(paths: Paths, record: dict) -> None:
    """One line per run in runs/runs.log: scheduled runs use pythonw, which has no console to print to."""
    trace.mark("end", f"{record.get('status')} {record.get('error') or ''}".strip())
    with open(paths.runs_dir / "runs.log", "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": iso(now_tpe())} | record, ensure_ascii=False, default=str) + "\n")


def _print_notify(title: str, message: str, level: str = "info") -> None:
    print(f"[{level}] {title}：{message}")


def _dry_run_paths(paths: Paths, stamp: str) -> Paths:
    """Scratch inbox, outbox, memory and runs folders, so a dry run never reaches what gets uploaded or what the
    next real run reads; history and snapshots stay shared because they only ever hold real data."""
    root = paths.runs_dir / "dryrun" / stamp
    scratch = replace(paths, runs_dir=root / "runs", inbox_dir=root / "inbox", outbox_dir=root / "outbox",
                      memory_dir=root / "memory")
    for d in (scratch.runs_dir, scratch.inbox_dir, scratch.outbox_dir, scratch.memory_dir):
        d.mkdir(parents=True, exist_ok=True)
    for f in paths.inbox_dir.iterdir():
        if f.is_file():
            shutil.copy2(f, scratch.inbox_dir / f.name)
    for name in ("journal.jsonl", REBUILD_FILE):        # the rebuild allowance as the real run sees it
        if (paths.memory_dir / name).exists():
            shutil.copy2(paths.memory_dir / name, scratch.memory_dir / name)
    return scratch


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    finally:
        trace.stop()


def _main(argv: list[str] | None) -> int:
    global notify
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")     # the console code page cannot print ≥
    ap = argparse.ArgumentParser(prog="agent.run_daily")
    ap.add_argument("--mode", choices=("prelim", "final", "check", "review"), required=True)
    ap.add_argument("--datapack", type=Path)
    ap.add_argument("--trade-date", type=date.fromisoformat)
    ap.add_argument("--dry-run", action="store_true",
                    help="no waiting or retries; scratch inbox/outbox/memory under runs/dryrun/; notifications printed")
    ap.add_argument("--deadline", default=None, help="HH:MM a waiting run keeps retrying until (default 23:00 evening, 08:30 morning)")
    ap.add_argument("--no-portal", action="store_true", help="do not download or submit through the website")
    ap.add_argument("--llm", dest="llm", action="store_true", default=None,
                    help="run the LLM version even before llm.yaml's enabled_from (dry runs)")
    ap.add_argument("--no-llm", dest="llm", action="store_false", help="send only the program version")
    a = ap.parse_args(argv)
    paths = load_paths()
    portal = None
    if a.dry_run:
        paths = _dry_run_paths(paths, now_tpe().strftime("%Y%m%d-%H%M%S"))
        notify = _print_notify
    elif not a.no_portal:
        pcfg = load_portal()
        if pcfg.get("enabled") and Path(pcfg["profile_dir"]).exists():     # no profile yet: Plan 1's manual flow
            portal = RealPortal(pcfg)
    trace.start(paths.runs_dir / "trace.log", a.mode)
    lock = paths.data_dir / "run.lock"
    for _ in range(LOCK_WAIT[0]):
        if not _locked(lock):
            break
        _time.sleep(LOCK_WAIT[1])
    if _locked(lock):
        trace.mark("lock", "still held, round skipped")
        print("another run is in progress")
        notify("這一輪沒有執行", f"另一個執行到 {now_tpe():%H:%M} 還沒結束（{lock}）；{a.mode} 這一輪略過", "warning")
        return 2
    lock.write_text(iso(now_tpe()), encoding="utf-8")
    trace.mark("lock", "taken")
    trade_date = a.trade_date
    try:
        if a.datapack:
            name = a.datapack.name if a.datapack.name.startswith("DataPack_") else f"DataPack_{a.datapack.name}"
            shutil.copy2(a.datapack, paths.inbox_dir / name)
        if a.mode == "check":
            out = run_check(paths, trade_date or now_tpe().date(), portal=portal)
        elif a.mode == "review":
            out = run_review(paths, default_fetchers(paths), now_tpe(), portal=portal)
        else:
            # The DataPack decides the trade date (design §5.8: if the window is open, submit; never our calendar).
            # The morning only waits when nothing went out last night and the settlement is still missing
            # (design §3: every 30 minutes until 08:30).
            final = a.mode == "final"
            deadline = a.deadline or ("08:30" if final else "23:00")
            wait_s = 1800 if final else 600
            attempt = 0
            while True:
                attempt += 1
                trace.mark("attempt", str(attempt))
                try:
                    if final:
                        out = run_final(trade_date or now_tpe().date(), paths, default_fetchers(paths), now_tpe(),
                                        portal=portal, sleep_fn=(lambda s: None) if a.dry_run else _time.sleep,
                                        llm=a.llm)
                    else:
                        out = run_prelim(trade_date, paths, default_fetchers(paths), now_tpe(), portal=portal,
                                         llm=a.llm)
                except Exception as e:           # a source down at 19:30 is usually back ten minutes later
                    if a.dry_run or now_tpe().strftime("%H:%M") >= deadline:
                        raise
                    (paths.runs_dir / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                    _announce_once(("error", trade_date), f"執行出錯，{wait_s // 60} 分鐘後重試",
                                   f"{type(e).__name__}: {e}"[:200], "warning")
                    out = None
                if out is not None and (out.status not in ("waiting_datapack", "waiting_settlement") or a.dry_run):
                    break
                if now_tpe().strftime("%H:%M") >= deadline:
                    notify("放棄等待", f"到 {deadline} 還是 {out.status if out else '出錯'}，請手動處理", "error")
                    if out is None:
                        raise RuntimeError("no successful attempt before the deadline")
                    break
                trace.mark("wait", f"{out.status if out else 'error'}, {wait_s}s")
                _wait_unlocked(lock, wait_s)
        result = {"mode": a.mode, "trade_date": trade_date, "status": out.status,
                  "dplan": str(out.dplan_path) if out.dplan_path else None, "issues": out.issues, "notes": out.notes[:10]}
        _log_run(paths, result)
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
        return EXIT[out.status]
    except Exception as e:
        err = paths.runs_dir / "last_error.txt"
        err.write_text(traceback.format_exc(), encoding="utf-8")
        _log_run(paths, {"mode": a.mode, "trade_date": trade_date, "status": "error", "error": f"{type(e).__name__}: {e}"})
        notify("執行失敗", f"{type(e).__name__}: {e}"[:200], "error")
        print(traceback.format_exc())
        return 2
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
