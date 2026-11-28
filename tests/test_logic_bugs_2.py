"""第二輪邏輯錯誤的重現測試（2026-11-02 檢查，main 65bbce5）。

範圍是比賽後段與行事曆、清晨輪、D-Plan 組裝與驗證、網站自動化、名次與檢討；第一輪（tests/test_logic_bugs.py）已涵蓋的
時間對齊、缺值、重跑覆蓋、閘門與合併不重複。找到的 4 個 11/2 都已修好，現在是一般的回歸測試；原本的錯誤說明留在各測試
上方的「修正前」註解。

`raises=` 限定了預期的失敗型態。前置條件用 `require()`（`pytest.fail`）檢查：前置條件不成立時會直接報錯，
不會被當成預期中的失敗。所有測試都只用測試資料，不連網、不呼叫真的 claude、不發通知（tests/conftest.py）。
"""
import json
from dataclasses import replace
from datetime import date, datetime

import pytest

import agent.run_daily as rd
from agent.config import load_rules, load_strategy
from agent.day import prepare_day
from agent.dplan.merge import claude_book, merge_decision
from agent.features.baselines import build_baseline, last_days
from agent.features.shortlist import day_shortlist
from agent.ingest.datapack import find_latest_datapack, load_datapack
from agent.journal import load_journal
from agent.llm.decision import Decision, Override
from agent.risk.gate import GateContext, run_gate
from agent.risk.llm_checks import budget_for, check_cash_target, check_mechanical, check_tilt
from agent.timeutil import TPE
from tests.baseline_helpers import held_pack, make_ctx
from tests.test_rank import real_board
from tests.world_helpers import NOW, FakeFlowPortal, fixture_fetchers, make_world, run_day1, write_day2_pack, write_pack

MORNING = datetime(2026, 10, 28, 5, 40, tzinfo=TPE)
LOGIC = "測試用的市場判斷，至少二十個字的內容。"


def require(condition: bool, message: str) -> None:
    """測試情境本身的前置條件；不成立時直接報錯，不算預期失敗。"""
    if not condition:
        pytest.fail(f"前置條件不成立：{message}")


def decision(target_cash: float, overrides: dict[str, float]) -> Decision:
    return Decision("prelim", "neutral", target_cash, ("mkt.tw",), LOGIC, None, "mid", (),
                    tuple(Override(t, w, ("i1",), "none") for t, w in overrides.items()), ())


def gate_ctx(ctx, compliance: frozenset[str]) -> GateContext:
    return GateContext(ctx.dp, ctx.prev_close, ctx.features, ctx.universe, ctx.strategy, ctx.rules, "neutral", "neutral",
                       ctx.holding_days, ctx.thesis_broken, list(ctx.etfs), ctx.trade_date, ctx.is_day1,
                       ctx.regime_changed, None, compliance, ctx.halted)


def current_weights(ctx) -> dict[str, float]:
    nav = ctx.dp.account.nav_tradable
    return {c: n * ctx.prev_close[c] / nav for c, n in ctx.dp.tradable_shares.items()}


# ---- 比賽後段與行事曆 -------------------------------------------------------------------------------------------


# 修正前（11/2）：agent/llm_stage.py:159-166 與 agent/risk/gate.py:165-170：LLM 版的換手上限只分第一天、盤勢改變、事件日與平日，沒有「最後 3 個交易日只做合規性交易」（strategy.yaml 的 last_days_no_rebalance；設計 §6.4、README §3）；這條規則只套在程式版（agent/features/baselines.py:308-313），合併（agent/dplan/merge.py）與閘門都不知道。11/25–11/27 名次規則沒有觸發時，Claude 在調整預算內新增一檔、減碼一檔，合併、閘門與 LLM 專屬檢查全部通過，保底輪與清晨輪（11/27 前一晚只交程式版或夜盤觸發時）的 LLM 版照樣換股，每天最多到 12–15% 換手（盤勢改變當天 25%）
def test_the_last_three_trading_days_allow_only_compliance_trades_in_the_llm_version():
    w0 = {"2330": 0.21} | {f"{3001 + i}": 0.058 for i in range(11)} | {"2801": 0.025, "2802": 0.025}
    w0 |= {f"{3014 + i}": 0.01 for i in range(5)} | {"3026": 0.01, "3036": 0.01}             # 21 檔，現金約 3%
    ctx = make_ctx(held_pack(w0, 1 - sum(w0.values())), day1=False, holding_days=dict.fromkeys(w0, 10),
                   trade_date=date(2026, 11, 25))                 # make_ctx 用原策略：名次規則沒有觸發
    S = ctx.strategy
    require(ctx.trade_date in ctx.rules["trading_days"][-S["last_days_no_rebalance"]:], "11/25 是最後 3 個交易日之一")
    current = ctx.dp.tradable_shares
    base = build_baseline(ctx, "neutral")
    require(base.target_shares == current and not base.compliance, "程式版當天只做合規性交易（這裡沒有，所以完全不動）")
    cur_w = current_weights(ctx)
    shortlist = day_shortlist(ctx.features, ctx.universe, base, set(cur_w), frozenset(), S)
    new = next(c for c in shortlist.ai if c not in base.weights)
    over = {new: 0.03, "3010": base.weights["3010"] - 0.03}       # Claude：新增一檔 3%、減碼一檔 3 個百分點
    d = decision(0.03, over)
    book = claude_book(base.weights, d, cur_w)
    # llm_stage.py:166 給的上限，以及 :173-178 的檢查（這個情境沒有持股旗標，check_flags 一定通過）
    m = merge_decision(ctx, base.weights, base.compliance, d, cur_w, S["regimes"]["neutral"]["turnover"])
    errs = (run_gate(gate_ctx(ctx, base.compliance), m.target_shares)
            + check_tilt(base.weights, book, budget_for(S, "prelim", False, "mid"), set(shortlist.all), S["tsmc_code"])
            + check_cash_target(d, tuple(S["regimes"]["neutral"]["cash"])) + check_mechanical(m))
    traded = {c: (current.get(c, 0), m.target_shares.get(c, 0)) for c in sorted(set(current) | set(m.target_shares))
              if m.target_shares.get(c, 0) != current.get(c, 0)}
    assert errs or not traded, f"最後 3 個交易日的 LLM 版仍會換股（原股數, 目標股數）：{traded}；{m.fixes}"


# 修正前（11/2）：agent/features/rank.py:111-115 與 agent/day.py:362-364：排行榜「應該結算到哪天」用 rules.yaml 的靜態交易日曆推（交易日的前一天），不看資料包的 as_of_date；rules.yaml:16 自己寫交易日以資料包為準。臨時休市（像 10/23 颱風）的隔天，截至 as-of 收盤的排行榜被判成「還停在舊的一天」，名次模式從落後掉回 near（清晨輪沿用）：三份基準組合當天改回原策略（核心 10–12 檔、每檔 3–9%，台積電回到盤勢原本的 18–24%）並往那裡調整，隔天又回到落後模式（核心 8–9 檔、每檔 7–9%，偏多與中性的台積電 12–14%）調回來，來回多付一次交易成本
def test_the_board_of_the_last_session_before_a_closure_is_not_taken_as_stale(tmp_path):
    asof = date(2026, 11, 17)                                     # 11/18 臨時休市：下一個交易日是 11/19
    paths, frame, taiex = make_world(tmp_path, asof, {}, asof)
    write_pack(tmp_path, "spec_3_1.json", team_id="TEAM_11291", trade_date="2026-11-19", as_of_date=str(asof))
    board = real_board(0.95e9, [1.10e9] * 5 + [1.08e9] + [1.00e9] * 6, day=str(asof))      # 截至 11/17 收盤，明顯落後
    day = prepare_day(date(2026, 11, 19), paths, fixture_fetchers(frame, taiex),
                      datetime(2026, 11, 18, 19, 35, tzinfo=TPE), ranking=board)
    require(day.asof == asof and day.dp.as_of_date == asof, "資料包的部位算到 11/17，和排行榜同一天")
    assert day.rank.mode == "lag", f"名次模式 {day.rank.mode}：{day.rank.note}"


# ---- 清晨輪 -----------------------------------------------------------------------------------------------------


# 修正前（11/2）：agent/run_daily.py:266-268：清晨輪只在 inbox 找當天的資料包，找不到就回報 ok（「清晨輪不用調整」）結束，不下載、也不跑晚上那輪；和 run_final 的說明（:264-265「前一晚什麼都沒送出，就改跑晚上那輪」、:270-271）與設計 §5.1 不符。前一晚網站讀不到資料包（平台維護、API 錯誤、登入過期到半夜才重新登入）而什麼都沒送出時，清晨平台已經恢復也不會補交，07:30 的核對只發通知，當天漏交（初賽最多只能漏 2 天）
def test_a_morning_with_nothing_sent_and_no_pack_in_the_inbox_still_runs_the_evening_round(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    pack = write_day2_pack(tmp_path, paths, frame, {})
    on_portal = tmp_path / "portal" / pack.name
    on_portal.parent.mkdir()
    pack.replace(on_portal)                                       # 10/27 晚上網站讀不到：10/28 的資料包沒有進 inbox
    require(find_latest_datapack(paths.inbox_dir, date(2026, 10, 28)) is None, "inbox 沒有 10/28 的資料包")
    require(not [r for r in load_journal(paths.memory_dir) if r.get("trade_date") == "2026-10-28"], "前一晚什麼都沒送出")
    portal = FakeFlowPortal(pack=on_portal, window_open=True, trading_day="2026-10-28")       # 清晨網站已經恢復
    out = rd.run_final(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), MORNING, portal=portal,
                       sleep_fn=lambda s: None, llm=False)
    assert [d for _, d in portal.submitted] == [date(2026, 10, 28)], f"清晨輪沒有補交 10/28：{out.status} {out.notes}"


# ---- D-Plan 組裝與驗證 ------------------------------------------------------------------------------------------


# 修正前（11/2）：agent/dplan/validate.py:129-133（自我檢查 C4）：每一檔交易後的權重都和上限比，不排除當天不能交易（停牌或沒有收盤價）的持股；閘門已經放行這種被動超限（agent/risk/gate.py:100-102，第一輪修正），自我檢查卻回 WEIGHT_CAP，agent/day.py:515-526 把版本標成 failed，agent/run_daily.py:166、170 不放進 outbox、不送出、也不跑 LLM 版（續抱版走同一個自我檢查）。平台對沒有加碼的被動超限只記提示，這裡卻整天漏交；停牌持續幾天就連續漏交
def test_a_halted_passive_overweight_does_not_stop_the_evening_submission(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    held = load_journal(paths.memory_dir)[-1]["holdings"]
    close = {c: float(frame.loc[date(2026, 10, 27), c]) for c in held}
    big = max((c for c in held if c != "2330"), key=lambda c: (held[c] * close[c], c))
    others = 1.2e8 + sum(n * close[c] for c, n in held.items() if c != big)       # write_day2_pack 的現金 1.2 億
    shares = int(0.105 / 0.895 * others / close[big] / 1000) * 1000                  # 漲到約 10.5%：被動超限
    write_day2_pack(tmp_path, paths, frame, {big: (shares, close[big])})
    pack = load_datapack(find_latest_datapack(paths.inbox_dir, date(2026, 10, 28)))
    weight = next(h.tradable_weight for h in pack.holdings if h.code == big)
    require(weight > 0.10, f"{big} 在資料包的權重 {weight:.2%} 超過 10%")
    fetchers = replace(fixture_fetchers(frame, taiex), halts=lambda day, store: ({big}, []))     # 10/28 停止交易
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    out = rd.run_prelim(date(2026, 10, 28), paths, fetchers, NOW, portal=portal)
    gate = json.loads((paths.runs_dir / "2026-10-28" / "prelim" / "gate.json").read_text(encoding="utf-8"))
    require(any(not errs for errs in gate.values()), f"閘門讓某個盤勢的程式版通過：{gate}")
    assert portal.submitted, f"程式版沒有送出：{out.status} {out.issues[:2]}"


def test_the_last_days_are_the_calendars_last_three():
    R, S = load_rules(), load_strategy()
    assert [d for d in (date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27))
            if last_days(d, R, S)] == [date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)]
    assert not last_days(date(2026, 11, 27), R, S | {"last_days_no_rebalance": 0})      # 0 不是「整段期間」
