"""已知邏輯錯誤的重現測試（2026-11-02 檢查，main 459aeb0）。

11/2 已修好 11 個，現在是一般的回歸測試；原本的錯誤說明留在各測試上方的「修正前」註解。
還沒修的 2 個（費半的日期對齊、同日重跑覆蓋紀錄）標成 xfail(strict=True)：
- 現在：預期失敗，不影響整套測試的結果。
- 修好之後：測試會通過；strict 會把它變成 XPASS 而讓整套失敗，提醒把標記拿掉。

`raises=` 限定了預期的失敗型態。前置條件用 `require()`（`pytest.fail`）檢查：前置條件不成立時會直接報錯，
不會被當成預期中的失敗。所有測試都只用測試資料，不連網、不呼叫真的 claude、不發通知。
"""
import json
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import agent.ingest.earnings as em
import agent.run_daily as rd
from agent.day import _read_panel, prepare_day, save_state, taiex_ret20, unbuyable
from agent.dplan.merge import merge_decision
from agent.features.baselines import build_baseline
from agent.features.history import History, append_official_day
from agent.features.shortlist import Bench, _thesis_broken, day_shortlist, entry_prices
from agent.ingest.exrights import ExRight
from agent.ingest.flows import InstFlow, parse_tpex_insti, parse_twse_t86
from agent.ingest.intl import IntlQuote
from agent.ingest.market import build_market_day
from agent.ingest.parsing import NoData
from agent.ingest.quotes import DailyQuote
from agent.journal import load_journal
from agent.llm.decision import Decision, Override
from agent.risk.gate import GateContext, run_gate
from agent.risk.llm_checks import budget_for, check_tilt
from tests.baseline_helpers import held_pack, make_ctx
from tests.test_baselines import holding_weights
from tests.world_helpers import NOW, fixture_fetchers, make_world, run_day1, write_day2_pack, write_pack

OFFICIAL = Path(__file__).parent / "fixtures" / "official"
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


# ---- 時間對齊與缺值 -----------------------------------------------------------------------------------------------


# 修正前（11/2）：agent/day.py:290-296：大盤抓取失敗時，market_panel 完全不寫入 as-of 這一列；agent/features/regime.py:36-44 的 5 日變化以「列」往回數，隔天起櫃買、費半、匯率的 5 日變化都多跨一個交易日
def test_a_failed_market_fetch_shifts_the_next_days_five_day_change(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 28), {}, date(2026, 10, 28))
    panel_csv = paths.history_dir / "market_panel.csv"
    full = _read_panel(panel_csv)
    full.drop(index=[date(2026, 10, 27), date(2026, 10, 28)]).to_csv(panel_csv, index_label="date")
    # 10/27 晚上（as of 10/27）證交所大盤資料抓不到，其餘照常
    write_pack(tmp_path, "spec_3_1.json", team_id="TEAM_11291")
    save_state(prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex, fail={"market"}), NOW), paths)
    # 10/28 晚上（as of 10/28）一切正常
    write_pack(tmp_path, "spec_3_1.json", team_id="TEAM_11291", trade_date="2026-10-29", as_of_date="2026-10-28")
    day = prepare_day(date(2026, 10, 29), paths, fixture_fetchers(frame, taiex), NOW + timedelta(days=1))
    otc = full["OTC"]
    want = otc[date(2026, 10, 28)] / otc[date(2026, 10, 21)] - 1          # 10/28 往前 5 個交易日是 10/21
    got = day.regime.raw["otc_5d"]
    assert got is None or got == pytest.approx(want), f"otc_5d {got:+.4%}：用的是 10/20→10/28，應為 10/21→10/28 {want:+.4%}"


# 修正前（11/2）：agent/day.py:435-439：taiex_ret20 不檢查最後一筆加權指數是不是 as-of 當天；當天大盤抓不到時用前一天的 20 日報酬，論點失效的「20 日報酬落後加權」就拿 as-of 的個股報酬比前一天的大盤（regime.py 已修好的同一類錯誤）
def test_the_taiex_20_day_return_needs_the_as_of_close():
    days = [d for d in pd.bdate_range("2026-09-01", "2026-10-28").date]
    panel = pd.DataFrame({"TAIEX": np.linspace(20000.0, 21000.0, len(days))}, index=days)
    asof = date(2026, 10, 28)
    require(taiex_ret20(panel, asof) is not None, "as-of 當天有收盤時算得出 20 日報酬")
    assert taiex_ret20(panel.drop(index=asof), asof) is None


# 修正前（11/2）：agent/features/shortlist.py:101-104：_sold_every_day 取 flows 的最後 3 筆，不管是不是最後 3 個交易日；as-of 當天的法人資料抓不到時（agent/day.py:310 只發警告），就用前 3 天判定「連 3 日淨賣超」，論點失效會讓持股不受最短持有限制而被賣出
def test_three_days_of_net_selling_need_the_as_of_days_flows(tmp_path):
    asof = date(2026, 10, 27)
    paths, frame, taiex = make_world(tmp_path, asof, {}, asof)
    falling = np.linspace(400.0, 250.0, len(frame.index))          # 3037 一路下跌，收盤在 60 日線下
    frame["3037"] = falling
    h = History.load(paths.history_dir / "prices")
    h.adj_close["3037"], h.close["3037"], h.value["3037"] = falling, falling, falling * 3e6
    h.save(paths.history_dir / "prices")
    write_pack(tmp_path, "spec_3_1.json", team_id="TEAM_11291")    # 10/28 的資料包，持有 3037

    def flows(day, store):                                          # as-of 那天抓不到；之前每天都淨賣超
        if day == asof:
            raise RuntimeError("T86 抓不到（測試）")
        return {c: InstFlow(c, day, -1000, -1000) for c in frame.columns}, []

    day = prepare_day(date(2026, 10, 28), paths, replace(fixture_fetchers(frame, taiex), flows=flows), NOW)
    require(day.feats["3037"].above_ma60 is False, "3037 收盤在 60 日線下")
    require("3037" in day.dp.tradable_shares, "資料包持有 3037")
    require(any(t == "法人資料缺漏" for t, _, _ in day.alerts), "as-of 當天的法人資料確實缺漏")
    f = day.feats["3037"]
    require(f.raw.get("sue") is not None, "測試資料的 SUE 會先觸發論點失效，所以下面拿掉它，只看法人這一條")
    reason = _thesis_broken("3037", replace(f, raw=f.raw | {"sue": None}), day.flows, {}, Bench(None))
    assert reason is None, f"as-of 當天的法人資料不明，卻用前 3 天判定：{reason}"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "agent/features/market_panel.py:20-26 與 agent/day.py:295：SOX 存的是「執行當下最新的收盤」，不看報價屬於哪個美股交易日；"
    "週日晚上寫入的週五列與週一晚上寫入的週一列都是美股週五收盤，美股週四永遠不會出現。週一的費半單日漲跌恆為 0"
    "（agent/features/regime.py:131 的冷卻期例外不可能成立），週五列的單日漲跌則包含兩個美股交易日"))
def test_one_us_session_is_not_recorded_under_two_taiwan_dates(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 11, 2), {}, date(2026, 11, 2))
    panel_csv = paths.history_dir / "market_panel.csv"
    full = _read_panel(panel_csv)
    full.drop(index=[date(2026, 10, 29), date(2026, 10, 30), date(2026, 11, 2)]).to_csv(panel_csv, index_label="date")
    us = {date(2026, 10, 27): 100.0, date(2026, 10, 28): 101.0, date(2026, 10, 29): 96.0, date(2026, 10, 30): 91.0}

    def sox(day):                                                    # 那一輪執行時 Yahoo 最新的一根日線
        prev = max(d for d in us if d < day)
        return {"^SOX": IntlQuote("^SOX", day, us[day], us[prev], us[day] / us[prev] - 1)}

    # (交易日, as-of, 那一輪執行時最新的美股交易日)：週四 19:30、週日 19:30、週一 19:30
    runs = ((date(2026, 10, 30), date(2026, 10, 29), date(2026, 10, 28)),
            (date(2026, 11, 2), date(2026, 10, 30), date(2026, 10, 30)),
            (date(2026, 11, 3), date(2026, 11, 2), date(2026, 10, 30)))
    for k, (trade, asof, latest_us) in enumerate(runs):
        write_pack(tmp_path, "spec_3_1.json", team_id="TEAM_11291", trade_date=str(trade), as_of_date=str(asof))
        save_state(prepare_day(trade, paths, fixture_fetchers(frame, taiex, intl=sox(latest_us)), NOW + timedelta(days=k)),
                   paths)
    panel = _read_panel(panel_csv)
    fri, mon = panel.at[date(2026, 10, 30), "SOX"], panel.at[date(2026, 11, 2), "SOX"]
    assert fri != mon, f"週五與週一兩列都是美股 10/30 的收盤 {mon}"


CASES = {
    "twse_t86": lambda day: parse_twse_t86((OFFICIAL / "t86_20261022.json").read_bytes(), day),
    "tpex_insti": lambda day: parse_tpex_insti((OFFICIAL / "tpex_insti_20261022.json").read_bytes(), day),
    "mi_index_bfi82u": lambda day: build_market_day(day, (OFFICIAL / "fmtqik_202610.json").read_bytes(),
                                                    (OFFICIAL / "mi_index_ms_20261022.json").read_bytes(),
                                                    (OFFICIAL / "bfi82u_20261022.json").read_bytes(), None),
}


@pytest.mark.parametrize("case", sorted(CASES))
# 修正前（11/2）：agent/ingest/flows.py:28-40（T86、櫃買三大法人）與 agent/ingest/market.py:41-53、60-67（MI_INDEX、BFI82U）不核對回應裡的日期，別天的資料會被標成要求的那天；agent/ingest/sbl.py:22-27 與 quotes.py:68-71 都有這道檢查。agent/day.py:178-185 之後還會一直沿用存下的快照
def test_institutional_and_market_parsers_reject_another_days_payload(case):
    try:
        got = CASES[case](date(2026, 10, 21))              # 三份回應都是 10/22 的資料（date 欄位 20261022）
    except NoData:
        return
    assert not got, f"10/22 的回應被當成 10/21：{got!r}"[:200]


# 修正前（11/2）：agent/features/history.py:70：只還原「除權息日正好是這次寫入日」的事件；歷史跳過某個交易日（那晚沒有執行）而那天正好除息時，還原因子永遠不會套用，還原價出現假的跌幅（動能、波動、論點失效都受影響）
def test_an_ex_date_the_history_skipped_is_still_adjusted():
    d0, ex_day, d2 = date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)
    one = pd.DataFrame({"X": [100.0]}, index=[d0])
    h = History(one.copy(), one.copy(), one * 1e6)
    # 11/3 那晚沒有執行，歷史直接從 11/2 接到 11/4；X 在 11/3 除息 5 元
    append_official_day(h, d2, {"X": DailyQuote("X", d2, 96.0, 1000, 96_000.0, None)}, [ExRight("X", ex_day, 5.0, 0.0)])
    got = h.adj_close.at[d2, "X"] / h.adj_close.at[d0, "X"] - 1
    assert got == pytest.approx(96.0 / 95.0 - 1, abs=1e-6), f"還原報酬 {got:+.2%}：除息的 5 元被當成跌價"


# 修正前（11/2）：agent/run_daily.py:42、51 對「上一筆紀錄沒有、但現在仍持有」的股票（例如前一天的出清被整批作廢或排除）寫入 LONG_HELD（2000-01-01）；agent/features/shortlist.py:86-98 把它當成建倉日，建倉價變成歷史第一筆收盤（約一年前），「較建倉價跌 15%」的論點失效條件就跟一年前比
def test_a_holding_without_a_known_start_gets_no_year_old_entry_price():
    idx = [date(2025, 10, 1), date(2026, 10, 27), date(2026, 10, 28), date(2026, 10, 29)]
    closes = pd.DataFrame({"X": [200.0, 120.0, 118.0, 117.0]}, index=idx)
    history = History(closes, closes.copy(), closes * 1e6)
    journal = [{"status": "ok", "holdings_since": {"X": "2026-10-27"}},     # 10/27 買進 X
               {"status": "ok", "holdings_since": {}},                      # 10/28 計畫出清 X，但當天委託整批作廢
               {"status": "ok", "holdings_since": {"X": rd.LONG_HELD}}]     # 10/29 仍持有 X：journal_record 寫的值
    entry = entry_prices(journal, history, {"X"}).get("X")
    assert entry in (None, 120.0), f"建倉價 {entry}：取到歷史第一筆收盤，而不是 10/27 的 120"


# ---- 重跑覆蓋已記錄的值 -----------------------------------------------------------------------------------------


# 修正前（11/2）：agent/ingest/earnings.py:109-117：申報季每輪重抓目標季，結果直接取代快取裡的整季（只擋住完全空白）；其中一個市場的頁面是錯誤頁（觀測站的「查詢過於頻繁」頁解析起來是空的，fetch_ytd_eps 不會報錯）時，先前記錄的另一市場公司會從 eps_ytd.csv 消失，已公布家數與 SUE 隨之倒退
def test_a_partial_eps_refresh_keeps_filings_recorded_earlier(tmp_path, monkeypatch):
    target = (2026, 3)
    path = tmp_path / "eps_ytd.csv"
    lines = ["season,code,eps"] + [f"{y}Q{s},{c},{s}.0" for y, s in em._needed(target, 8) if (y, s) != target
                                   for c in ("2330", "3105")]
    path.write_text("\n".join(lines + ["2026Q3,2330,30.0", "2026Q3,3105,1.0"]) + "\n", encoding="utf-8")
    page = ("<html><body><table><tr><th>公司代號</th><th>公司名稱</th><th>基本每股盈餘（元）</th></tr>"
            "<tr><td>2330</td><td>台積電</td><td>30.5</td></tr></table></body></html>").encode()
    busy = "<html><body><center>查詢過於頻繁，請稍後再試！</center></body></html>".encode()
    monkeypatch.setattr(em, "http_get", lambda url, **kw: busy if "TYPEK=otc" in url else page)
    try:
        cache = em.refresh_eps(path, target, 8, tmp_path)
    except Exception:                      # 放棄這次更新也可以，但存檔裡已記錄的公司不能少
        cache = em._read(path)
    require(em._read(path).get(target, {}).get("2330") is not None, "上市公司的資料仍在")
    assert "3105" in cache.get(target, {}), "上櫃的 3105 先前已公布，重抓一次就從快取消失"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "agent/day.py:401 的 runs/<交易日>/<輪>/ 不分次，重跑同一交易日會覆蓋 D-Plan、regime.json、baselines.json、gate.json、"
    "facts.json、snapshots.json、code.diff 與 llm/；agent/run_daily.py:64 寫進 journal 的 dplan 路徑相同，"
    "第一次送出的 D-Plan 在本機就找不回來（11/1 晚上的重跑就是這樣）"))
def test_a_second_evening_run_keeps_the_first_runs_records(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    for now in (NOW, NOW + timedelta(hours=2)):                     # 第一次之後修好資料來源再重跑
        require(rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), now).status == "ok",
                "兩次保底輪都產生 D-Plan")
    first, second = [r for r in load_journal(paths.memory_dir) if r.get("trade_date") == "2026-10-28"]
    doc = json.loads(Path(first["dplan"]).read_text(encoding="utf-8"))
    assert doc["agent_metadata"]["run_started_at"] == first["time"], \
        f"第一筆紀錄指向的 D-Plan 已被第二次執行（{second['time']}）覆蓋"


# ---- 閘門與合併 --------------------------------------------------------------------------------------------------


# 修正前（11/2）：agent/risk/gate.py:100-103 的 E_PASSIVE_CAP 不排除停牌（或沒有收盤價）的持股；這種股票當天不能交易（基準組合 baselines.py:96、428-430 與 E_HALTED 都要求維持股數），閘門卻要它當天減碼，三種盤勢的程式版與 LLM 版都過不了，只能送續抱版
def test_a_halted_passive_overweight_does_not_block_the_baseline():
    w0 = {"2330": 0.21, "3001": 0.106} | {f"{3002 + i}": 0.05 for i in range(10)} | {"2801": 0.025, "2802": 0.025}
    w0 |= {f"{3014 + i}": 0.01 for i in range(9)}
    ctx = replace(make_ctx(held_pack(w0, 0.034), day1=False, holding_days=dict.fromkeys(w0, 10)),
                  halted=frozenset({"3001"}))                       # 3001 已被動超限（10.6%），交易日當天停牌
    base = build_baseline(ctx, "neutral")
    require(base.target_shares.get("3001") == ctx.dp.tradable_shares["3001"], "基準組合維持停牌股的股數")
    errs = run_gate(gate_ctx(ctx, base.compliance), base.target_shares)
    assert not [e for e in errs if e.code == "E_PASSIVE_CAP"], [(e.code, e.path) for e in errs]


# 修正前（11/2）：agent/dplan/merge.py:44-64 的機械性修正會砍持有未滿 5 天的持股：(1) 檔數超過上限時刪最小部位，不排除最短持有期內（也不排除停牌）的股票；(2) 加碼上限拿錨的權重（分母是交易後淨值）和現有權重（分母是交易前淨值）比，沒變的持股也像在加碼，已高於上限的（例如 20 日波動 >60% 的 4% 上限）會被砍到上限以下。閘門隨後回 E_MIN_HOLD，LLM 版只能重做
def test_the_merge_never_cuts_a_holding_inside_its_minimum_holding_period():
    w24 = holding_weights() | {"3019": 0.01, "3020": 0.01}         # 24 檔（上限），兩天前才買
    ctx = make_ctx(held_pack(w24, 1 - sum(w24.values())), day1=False, holding_days=dict.fromkeys(w24, 2))
    base = build_baseline(ctx, "neutral")
    current = ctx.dp.tradable_shares
    require(all(ctx.holding_days[c] < ctx.strategy["min_hold_days"] for c in current), "每一檔都在最短持有期內")
    # Claude 用現金新增一檔 3%，其餘照錨
    m = merge_decision(ctx, base.weights, base.compliance,
                       decision(1 - sum(base.weights.values()) - 0.03, {"3021": 0.03}), current_weights(ctx), 0.12)
    cut = {c: (n, m.target_shares.get(c, 0)) for c, n in current.items() if m.target_shares.get(c, 0) < n}
    assert not cut, f"合併砍了最短持有期內的持股（原股數, 合併後）：{cut}；{m.fixes}"


# 修正前（11/2）：agent/dplan/merge.py:58-64 先把檔數修到上限內，80-90 才做換手縮放；縮放讓錨要出清的持股留下不到 1% 的殘餘部位，檔數又超過上限，閘門回 E_COUNT。錨本身已用掉大部分換手額度時，Claude 在預算內的一般調整就會觸發
def test_turnover_scaling_does_not_push_the_holdings_over_the_maximum():
    w24 = holding_weights() | {"3019": 0.01, "3020": 0.01}         # 24 檔（上限），都持有很久
    ctx = make_ctx(held_pack(w24, 1 - sum(w24.values())), day1=False, holding_days=dict.fromkeys(w24, 10))
    base = build_baseline(ctx, "neutral")                            # 錨：基準組合自己出清兩檔、買進一檔
    anchor, cur_w = base.weights, current_weights(ctx)
    shortlist = day_shortlist(ctx.features, ctx.universe, base, set(cur_w), frozenset(), ctx.strategy)
    new = next(c for c in shortlist.ai if c not in anchor)
    over = {"3010": anchor["3010"] - 0.025, "3011": anchor["3011"] - 0.025, new: 0.025}   # Claude：減碼兩檔、新增一檔
    book = dict(anchor) | over
    require(check_tilt(anchor, book, budget_for(ctx.strategy, "prelim", False, "mid"), set(shortlist.all), "2330") == [],
            "Claude 的調整在預算內")
    require(len(book) <= ctx.strategy["holdings_target"]["max"], "合併前的檔數在上限內")
    require(sum(abs(book.get(c, 0) - cur_w.get(c, 0)) for c in set(book) | set(cur_w)) > 0.12, "總換手超過上限 12%")
    m = merge_decision(ctx, anchor, base.compliance, decision(1 - sum(book.values()), over), cur_w, 0.12)
    held = sum(1 for n in m.target_shares.values() if n > 0)
    assert held <= ctx.strategy["holdings_target"]["max"], f"合併後 {held} 檔；{m.fixes}"


# 修正前（11/2）：agent/features/shortlist.py:71-75 的防守池短名單用「最後一筆收盤」判斷能不能買，as-of 當天沒有收盤的股票仍會列入，Claude 就能選它（agent/llm_stage.py:117）；合併時 agent/features/baselines.py:446 取 self.px[c] 拋出 KeyError，整個 LLM 版直接失敗，不會收到 E_UNIVERSE 回饋重做
def test_every_ticker_claude_may_override_can_be_merged():
    ctx = make_ctx()                                                 # 第一天，全現金
    ctx = replace(ctx, prev_close={c: p for c, p in ctx.prev_close.items() if c != "2805"})   # 2805 as-of 當天沒有收盤
    base = build_baseline(ctx, "neutral")
    shortlist = day_shortlist(ctx.features, ctx.universe, base, set(), frozenset(), ctx.strategy)
    allowed = (set(shortlist.all) | set(base.weights)) & set(ctx.universe)       # parse_decision 接受的股票
    for c in sorted(allowed - set(ctx.prev_close)):
        merge_decision(ctx, base.weights, base.compliance, decision(0.12, {c: 0.02}), {}, None)


def test_the_shortlist_offers_only_names_with_todays_close():
    ctx = make_ctx()
    ctx = replace(ctx, prev_close={c: p for c, p in ctx.prev_close.items() if c != "2805"})   # 2805 as-of 當天沒有收盤
    base = build_baseline(ctx, "neutral")
    require("2805" in day_shortlist(ctx.features, ctx.universe, base, set(), frozenset(), ctx.strategy).all,
            "不排除時 2805 會列入防守池")
    assert "2805" not in day_shortlist(ctx.features, ctx.universe, base, set(), unbuyable(ctx), ctx.strategy).all
