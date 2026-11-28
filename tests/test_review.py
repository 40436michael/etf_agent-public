import json
import shutil
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd

import agent.run_daily as rd
from agent.config import load_rules
from agent.features.rank import RankState
from agent.ingest.datapack import load_datapack
from agent.ingest.snapshots import save_snapshot
from agent.ingest.yahoo import YahooSeries
import agent.review as rv
from agent.review import (DayReview, daily_review, day_quotes, rank_line, review_days, review_notices, review_text,
                          review_weeks, save_review, us_week_line, week_text)
from agent.timeutil import TPE
from agent.universe import load_universe
from tests.llm_helpers import FakeRunner, decision_for, ok
from tests.world_helpers import FakeFlowPortal, NOW, fixture_fetchers, run_day1, write_day2_pack, write_pack

NAMES = {c: s.name for c, s in load_universe().items()}
D = date(2026, 10, 28)
PANEL = pd.DataFrame({"TAIEX": [20000.0, 20460.0]}, index=[date(2026, 10, 27), D])


def _pack(tmp, trade_date, as_of, cash, rows):
    """rows: code -> (shares, close of the as-of day)."""
    nav = cash + sum(n * p for n, p in rows.values())
    holdings = [{"code": c, "shares": n, "receivable_shares": 0, "close_price": p, "tradable_weight": round(n * p / nav, 6)}
                for c, (n, p) in sorted(rows.items())]
    account = {"cash": cash, "cash_ratio_tradable": round(cash / nav, 6), "nav_tradable": nav, "aum": nav,
               "receivable_cash": 0.0, "holdings_count": len(holdings)}
    return load_datapack(write_pack(tmp, "spec_3_1.json", team_id="TEAM_11291", trade_date=trade_date, as_of_date=as_of,
                                    account=account, holdings=holdings))


def _quotes(store, day, rows):
    """rows: code -> (close, VWAP), in the exchange's STOCK_DAY_ALL format."""
    body = [{"Date": f"{day.year - 1911}{day:%m%d}", "Code": c, "Name": NAMES.get(c, c), "TradeVolume": "1000",
             "TradeValue": f"{vwap * 1000:.2f}", "ClosingPrice": f"{close:.2f}", "Change": "0.00"}
            for c, (close, vwap) in rows.items()]
    save_snapshot(store, "twse.stock_day_all", "https://fixture.test/stock_day_all", "twse",
                  datetime(day.year, day.month, day.day, 18, 30, tzinfo=TPE), json.dumps(body).encode("utf-8"))


def _dplan(path, orders):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"orders": [{"ticker": c, "side": s, "shares": n} for c, s, n in orders]}), encoding="utf-8")
    return path


def _world(tmp, *, quotes=True, version="llm"):
    """10/28: the program version buys 1 lot of 3661 and 10 lots of 2344; the LLM version only the 2344 lots and
    stood. 2330 fell from 1,000 to 990, 3661 rose from its VWAP 3,000 to 3,030, 2344 from 168.5 to 172."""
    store, runs = tmp / "data" / "snapshots", tmp / "data" / "runs"
    start = _pack(tmp, "2026-10-28", "2026-10-27", 4_000_000.0, {"2330": (10_000, 1000.0), "3661": (2_000, 3000.0)})
    cash = 4_000_000.0 - 10_000 * 168.5 * (1 + 0.001425)
    end = _pack(tmp, "2026-10-29", "2026-10-28", cash,
                {"2330": (10_000, 990.0), "3661": (2_000, 3030.0), "2344": (10_000, 172.0)})
    if quotes:
        _quotes(store, D, {"2330": (990.0, 995.0), "3661": (3030.0, 3000.0), "2344": (172.0, 168.5)})
    program = _dplan(runs / "2026-10-28" / "prelim" / "D-Plan_TEAM_11291_2026-10-28.json",
                     [("3661", "BUY", 1000), ("2344", "BUY", 10_000)])
    llm = _dplan(runs / "2026-10-28" / "final" / "llm" / "D-Plan_TEAM_11291_2026-10-28.json", [("2344", "BUY", 10_000)])
    journal = [{"trade_date": "2026-10-28", "mode": "prelim", "status": "ok", "regime_used": "risk_on",
                "regime_suggested": "neutral", "version": version, "dplan": str(program if version == "program" else llm)},
               {"trade_date": "2026-10-28", "mode": "final", "status": "ok", "regime_used": "neutral",
                "regime_suggested": "neutral", "version": version, "dplan": str(program if version == "program" else llm)}]
    return journal, [start, end], store, runs


def test_a_day_is_reviewed_from_the_datapacks_and_that_days_vwaps(tmp_path):
    journal, packs, store, runs = _world(tmp_path)
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules())
    assert r.day == D and r.regime == "neutral" and r.suggested == "neutral" and r.version == "llm"
    assert abs(r.nav_ret - (packs[1].account.aum / packs[0].account.aum - 1)) < 1e-12
    assert abs(r.taiex_ret - 0.023) < 1e-12
    # 程式版多買 1 張 3661：均價 3,000 → 收盤 3,030 多賺 30,000，扣手續費 4,275
    assert abs(r.vs_program - (-30_000 + 3_000_000 * 0.001425)) < 0.01
    assert r.drivers == (("3661", -30_000.0),)
    assert r.best == (("3661", 60_000.0), ("2344", 35_000.0)) and r.worst == (("2330", -100_000.0),)
    assert r.pnl == (("3661", 60_000.0), ("2344", 35_000.0), ("2330", -100_000.0))


def test_the_text_says_what_the_llm_version_did_against_the_program_version(tmp_path):
    journal, packs, store, runs = _world(tmp_path)
    text = review_text(review_days(journal, packs, store, runs, PANEL, load_rules()), NAMES)
    line = text.splitlines()[-1]
    assert line.startswith("- 10/28：淨值 -0.04%，加權 +2.30%（超額 -2.34 個百分點）；盤勢中性")
    assert "送出 LLM 版，比程式版少賺 2.6 萬元（3661 世芯-KY -3.0 萬）" in line
    assert "賺最多 3661 世芯-KY +6.0 萬、2344 華邦電 +3.5 萬" in line and "賠最多 2330 台積電 -10.0 萬" in line
    assert "運氣" in text.splitlines()[0]


BETAS = {"2330": 1.0, "3661": 1.5, "2344": 2.0}


def test_a_day_splits_its_excess_return_into_beta_and_selection(tmp_path):
    journal, packs, store, runs = _world(tmp_path)
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules(), betas=BETAS)
    # 開盤前：2330 1,000 萬 × 1.0、3661 600 萬 × 1.5；收盤後再加 2344 172 萬 × 2.0；現金算 0
    b0 = (10_000_000 * 1.0 + 6_000_000 * 1.5) / packs[0].account.aum
    b1 = (9_900_000 * 1.0 + 6_060_000 * 1.5 + 1_720_000 * 2.0) / packs[1].account.aum
    assert abs(r.beta - (b0 + b1) / 2) < 1e-12
    text = review_text([r], NAMES)
    assert "（超額 -2.34 個百分點：beta 1.04 貢獻 +0.08、選股 -2.42）" in text.splitlines()[-1]
    assert "beta 貢獻" in text.splitlines()[0]


def test_a_holding_without_a_beta_counts_as_one(tmp_path):
    journal, packs, store, runs = _world(tmp_path)
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules(), betas={"2330": 1.0, "3661": 1.5})
    b1 = (9_900_000 * 1.0 + 6_060_000 * 1.5 + 1_720_000 * 1.0) / packs[1].account.aum
    assert abs(r.beta - (0.95 + b1) / 2) < 1e-12


def test_without_betas_the_excess_return_is_not_split(tmp_path):
    journal, packs, store, runs = _world(tmp_path)
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules())
    assert r.beta is None and "beta" not in review_text([r], NAMES)


UNI = load_universe()
AI = sorted(c for c, s in UNI.items() if s.is_ai)
GROUPS = {c: "台積電" if c == "2330" else s.theme_group for c, s in UNI.items()}
GROUP_RET = {"台積電": -0.01, "晶圓與封測": -0.01, "IC 設計": 0.01, "記憶體": 0.02}     # every other group 0


def _ai_quotes(store, day):
    """Every AI stock's close and change (STOCK_DAY_ALL): each moves by its group's GROUP_RET; the held ones close as
    in _world (2330 −1%, 3661 +1%, 2344 +2% on the day)."""
    held = {"2330": (990.0, 995.0), "3661": (3030.0, 3000.0), "2344": (172.0, 168.5)}
    body = []
    for c in AI:
        close, vwap = held.get(c, (100.0, 100.0))
        r = GROUP_RET.get(GROUPS[c], 0.0)
        body.append({"Date": f"{day.year - 1911}{day:%m%d}", "Code": c, "Name": NAMES[c], "TradeVolume": "1000",
                     "TradeValue": f"{vwap * 1000:.2f}", "ClosingPrice": f"{close:.4f}",
                     "Change": f"{close - close / (1 + r):.6f}"})
    save_snapshot(store, "twse.stock_day_all", "https://fixture.test/stock_day_all", "twse",
                  datetime(day.year, day.month, day.day, 18, 30, tzinfo=TPE), json.dumps(body).encode("utf-8"))


def _group_day(tmp):
    journal, packs, store, runs = _world(tmp, quotes=False)
    _ai_quotes(store, D)
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules(), groups=GROUPS, bench=set(AI))
    return r, packs


def test_a_day_splits_its_return_against_the_ai_equal_weight_by_group(tmp_path):
    r, packs = _group_day(tmp_path)
    n = Counter(GROUPS[c] for c in AI)
    assert abs(r.ai_ret - sum(n[g] * x for g, x in GROUP_RET.items()) / len(AI)) < 1e-6
    # allocation and selection add up to what the holdings made over the AI equal weight; costs are the rest
    pnl = (990 - 1000) * 10_000 + (3030 - 3000) * 2_000 + (172 - 168.5) * 10_000
    assert abs(r.alloc + r.select - (pnl / packs[0].account.aum - r.ai_ret)) < 1e-9
    fx = {g: (a, s) for g, a, s in r.groups}
    # 2330 and 3661 moved with their groups: no selection; 2330 at about half the book against 1/90 of the benchmark
    assert abs(fx["台積電"][1]) < 1e-4 and abs(fx["IC 設計"][1]) < 1e-4
    w = (10_000_000 / packs[0].account.aum + 9_900_000 / packs[1].account.aum) / 2
    assert abs(fx["台積電"][0] - (w - 1 / len(AI)) * (-0.01 - r.ai_ret)) < 1e-6
    assert "現金" in fx and fx["現金"][1] == 0


def test_the_text_says_how_the_day_did_against_the_ai_equal_weight(tmp_path):
    r, _ = _group_day(tmp_path)
    text = review_text([r], NAMES)
    worst = min(r.groups, key=lambda x: x[1] + x[2])
    best = max(r.groups, key=lambda x: x[1] + x[2])
    other = r.nav_ret - r.ai_ret - r.alloc - r.select
    assert (f"相對 AI 股等權（{r.ai_ret:+.2%}）超額 {(r.nav_ret - r.ai_ret) * 100:+.2f}：族群配置 {r.alloc * 100:+.2f}、"
            f"族群內選股 {r.select * 100:+.2f}、其他 {other * 100:+.2f}，最拖累 {worst[0]} {(worst[1] + worst[2]) * 100:+.2f}、"
            f"最有幫助 {best[0]} {(best[1] + best[2]) * 100:+.2f}") in text.splitlines()[-1]
    assert worst[0] == "台積電" and "族群配置" in text.splitlines()[0]


def test_without_most_ai_quotes_the_day_is_not_split_by_group(tmp_path):
    journal, packs, store, runs = _world(tmp_path)          # only the three held names are quoted
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules(), groups=GROUPS, bench=set(AI))
    assert r.ai_ret is None and r.groups == () and "族群" not in review_text([r], NAMES)


def test_a_week_sums_the_group_split_of_its_days():
    fx = (("台積電", 0.004, 0.0), ("記憶體", -0.002, -0.001), ("現金", 0.0005, 0.0))
    days = [replace(r, ai_ret=a, alloc=0.0045 + i * 0.001, select=-0.001, groups=fx)
            for i, (r, a) in enumerate(zip(_week1(), (0.01, -0.01, 0.02, 0.0)))]
    [w], _ = review_weeks(days, CAL)
    assert abs(w.ai_ret - (1.01 * 0.99 * 1.02 - 1)) < 1e-12
    assert abs(w.alloc - (0.018 + 0.006)) < 1e-12 and abs(w.select - -0.004) < 1e-12
    assert abs(dict((g, a + s) for g, a, s in w.groups)["記憶體"] - -0.012) < 1e-12
    line = week_text([w], [], NAMES).splitlines()[-1]
    # 淨值 1.01 × 0.995 × 1.02 − 1 = +2.505%，AI 等權 +1.990%：超額 +0.515 = 配置 +2.40 + 選股 −0.40 + 其他 −1.485
    assert "相對 AI 股等權（+1.99%）超額 +0.52：族群配置 +2.40、族群內選股 -0.40、其他 -1.48（逐日加總）" in line
    assert "最拖累 記憶體 -1.20、最有幫助 台積電 +1.60" in line


def test_a_week_with_a_day_missing_its_group_split_is_not_split():
    days = [replace(r, ai_ret=0.01, alloc=0.0, select=0.0, groups=(("台積電", 0.0, 0.0),)) for r in _week1()[:3]]
    [w], _ = review_weeks(days + _week1()[3:], CAL)
    assert w.ai_ret is None and "族群" not in week_text([w], [], NAMES)


def test_a_dry_run_finds_the_program_version_beside_the_version_that_stood(tmp_path):
    journal, packs, store, _ = _world(tmp_path)              # a dry run's runs folder holds none of the earlier days
    [r] = review_days(journal, packs, store, tmp_path / "dryrun" / "runs", PANEL, load_rules())
    assert r.vs_program is not None and r.drivers == (("3661", -30_000.0),)


def test_a_day_the_program_version_stood_has_no_comparison(tmp_path):
    journal, packs, store, runs = _world(tmp_path, version="program")
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules())
    assert r.version == "program" and r.vs_program is None
    assert "送出程式版" in review_text([r], NAMES)


def test_without_that_days_quotes_the_review_still_runs_on_the_closes(tmp_path):
    journal, packs, store, runs = _world(tmp_path, quotes=False)
    [r] = review_days(journal, packs, store, runs, PANEL, load_rules())
    assert r.vs_program is None and r.best == (("3661", 60_000.0),) and r.worst == (("2330", -100_000.0),)
    assert "缺當天均價" in review_text([r], NAMES)


def test_only_days_whose_settlement_is_out_are_reviewed(tmp_path):
    journal, packs, store, runs = _world(tmp_path)
    assert review_days(journal, packs[:1], store, runs, PANEL, load_rules()) == []
    assert review_text([], NAMES) == "每日檢討：還沒有結算完成的交易日。"


def test_day_quotes_reads_only_that_day_from_the_store(tmp_path):
    store = tmp_path / "snapshots"
    _quotes(store, date(2026, 10, 27), {"2330": (1000.0, 1001.0)})
    _quotes(store, D, {"2330": (990.0, 995.0)})
    q = day_quotes(store, D)
    assert q["2330"].close == 990.0 and q["2330"].value / q["2330"].volume == 995.0
    assert day_quotes(store, date(2026, 10, 29)) == {} and day_quotes(tmp_path / "none", D) == {}


def _review(day: date) -> DayReview:
    return DayReview(day, 0.01, 0.005, "neutral", "neutral", "llm", -12_345.0, (("3661", -10_000.0),),
                     (("2330", 1_000_000.0), ("2344", 500_000.0)), (("2317", -300_000.0),))


def test_a_day_the_hold_version_stood_is_named_as_such():
    r = DayReview(D, 0.0, None, "neutral", "neutral", "hold", None, (), (), ())
    assert review_text([r], NAMES).endswith("- 10/28：淨值 +0.00%；盤勢中性；送出續抱版")


def test_the_text_keeps_the_newest_days_within_its_limit():
    days = [date(2026, 10, 27), D, date(2026, 10, 29), date(2026, 10, 30), date(2026, 11, 2)]
    text = review_text([_review(d) for d in days], NAMES, max_chars=500)
    assert len(text) <= 500 and "11/02" in text and "10/27" not in text
    assert text == review_text([_review(d) for d in days], NAMES, max_chars=500)


WEEK1 = [date(2026, 10, 27), D, date(2026, 10, 29), date(2026, 10, 30)]
CAL = WEEK1 + [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6)]


def _day(d, nav, taiex, version="llm", vs=None, drivers=(), regime="neutral", pnl=()):
    return DayReview(d, nav, taiex, regime, "neutral", version, vs, drivers, (), (), pnl)


def _week1():
    """The LLM version stood three days: lost two, tied one; the program version stood the Friday."""
    return [_day(WEEK1[0], 0.01, 0.005, vs=-211_000.0, drivers=(("4979", -88_000.0),),
                 pnl=(("2330", 657_000.0), ("8046", -1_512_000.0))),
            _day(WEEK1[1], -0.005, 0.01, vs=-89_000.0, drivers=(("3661", -105_000.0),),
                 pnl=(("3661", 4_880_000.0), ("8046", 100_000.0))),
            _day(WEEK1[2], 0.02, 0.015, vs=30.0, regime="risk_on", pnl=(("3661", 120_000.0),)),
            _day(WEEK1[3], 0.0, -0.002, version="program", pnl=(("2330", -300_000.0),))]


def test_a_week_is_reviewed_once_its_friday_is_settled():
    [w], notes = review_weeks(_week1(), CAL)
    assert notes == [] and (w.number, w.first, w.last, w.days) == (1, WEEK1[0], WEEK1[-1], 4)
    assert abs(w.nav_ret - (1.01 * 0.995 * 1.02 - 1)) < 1e-12
    assert abs(w.taiex_ret - (1.005 * 1.01 * 1.015 * 0.998 - 1)) < 1e-12
    assert w.regimes == (("neutral", 3), ("risk_on", 1)) and w.versions == (("llm", 3), ("program", 1))
    assert (w.won, w.lost, w.tied, w.uncompared) == (0, 2, 1, 0) and abs(w.vs_program - -299_970.0) < 1e-6
    assert w.best == (("3661", 5_000_000.0), ("2330", 357_000.0)) and w.worst == (("8046", -1_412_000.0),)


def test_the_week_text_sums_up_the_week():
    text = week_text(*review_weeks(_week1(), CAL), NAMES)
    head, line = text.splitlines()
    assert head.startswith("每週檢討") and "運氣" in head
    assert line == ("- 第 1 週 10/27–10/30（4 個交易日）：淨值 +2.50%，加權 +2.82%（超額 -0.32 個百分點）；"
                    "盤勢中性 3 天、偏多 1 天；送出 LLM 版 3 天、程式版 1 天；"
                    "LLM 版和程式版比了 3 天（多賺 0 天、少賺 2 天、相同 1 天），合計少賺 30.0 萬元；"
                    "本週賺最多 3661 世芯-KY +500.0 萬、2330 台積電 +35.7 萬；賠最多 8046 南電 -141.2 萬")


def test_the_week_splits_its_excess_return_the_same_way():
    [w], _ = review_weeks([replace(r, beta=b) for r, b in zip(_week1(), (1.2, 1.1, 1.3, 1.0))], CAL)
    assert abs(w.beta - 1.15) < 1e-12
    assert abs(w.beta_ret - (1.006 * 1.011 * 1.0195 * 0.998 - 1)) < 1e-12      # 1 + beta × 加權, day by day
    line = week_text([w], [], NAMES).splitlines()[-1]
    assert "加權 +2.82%（超額 -0.32 個百分點：beta 1.15 貢獻 +0.66、選股 -0.98）" in line


def test_a_week_with_a_day_missing_its_beta_is_not_split():
    days = [replace(r, beta=1.2) for r in _week1()[:3]] + _week1()[3:]
    [w], _ = review_weeks(days, CAL)
    assert w.beta is None and w.beta_ret is None and "beta" not in week_text([w], [], NAMES)


def test_a_week_before_its_friday_settles_has_no_review_yet():
    assert review_weeks(_week1()[:3], CAL) == ([], [])
    assert week_text([], [], NAMES) == "每週檢討：還沒有結算完成的一週（週五結算後才有）。"


def test_a_week_missing_a_days_review_is_noted_instead_of_summed():
    weeks, notes = review_weeks([r for r in _week1() if r.day != D], CAL)
    assert weeks == [] and notes == ["第 1 週缺 1 天的檢討（10/28），沒有算週檢討"]
    assert week_text(weeks, notes, NAMES).endswith("\n- 第 1 週缺 1 天的檢討（10/28），沒有算週檢討")


def test_weeks_are_numbered_from_the_first_contest_week():
    weeks, _ = review_weeks([_day(d, 0.001, 0.0, version="program") for d in CAL], CAL)
    assert [(w.number, w.first, w.last, w.days) for w in weeks] == \
        [(1, WEEK1[0], WEEK1[-1], 4), (2, date(2026, 11, 2), date(2026, 11, 6), 5)]
    line = week_text(weeks, [], NAMES).splitlines()[-1]
    assert line.startswith("- 第 2 週 11/02–11/06（5 個交易日）：淨值 +0.50%") and "送出 程式版 5 天" in line
    assert "比了" not in line


def test_the_memory_section_carries_the_daily_and_the_weekly_review(tmp_path, monkeypatch):
    seen = {}

    def fake_days(journal, packs, store, runs_dir, panel, rules, n=5, betas=None, groups=None, bench=None):
        seen["n"], seen["betas"], seen["groups"], seen["bench"] = n, betas, groups, bench
        return _week1()

    monkeypatch.setattr(rv, "review_days", fake_days)
    day = SimpleNamespace(journal=[], dp=None, panel=PANEL, rules={"trading_days": [str(d) for d in CAL]},
                          universe=load_universe(), strategy={"tsmc_code": "2330"},
                          feats={"2330": SimpleNamespace(beta=1.05), "8046": SimpleNamespace(beta=None)})
    paths = SimpleNamespace(inbox_dir=tmp_path, snapshots_dir=tmp_path, runs_dir=tmp_path)
    daily, weekly = daily_review(day, paths).split("\n\n")
    assert seen["n"] is None and daily.startswith("每日檢討") and daily.count("\n- ") == 4
    assert seen["betas"] == {"2330": 1.05}                     # the program's betas, the ones it builds the book with
    assert seen["groups"]["2330"] == "台積電" and seen["groups"]["3661"] == "IC 設計" and len(seen["bench"]) == 90
    assert weekly.startswith("每週檢討") and "- 第 1 週 10/27–10/30（4 個交易日）" in weekly


def test_a_weekly_review_that_fails_leaves_the_daily_review_standing(tmp_path, monkeypatch):
    def broken(reviews, trading_days):
        raise ValueError("broken (fixture)")

    monkeypatch.setattr(rv, "review_days", lambda *a, **k: _week1())
    monkeypatch.setattr(rv, "review_weeks", broken)
    day = SimpleNamespace(journal=[], dp=None, panel=PANEL, rules={"trading_days": [str(d) for d in CAL]},
                          universe=load_universe(), strategy={"tsmc_code": "2330"}, feats={})
    paths = SimpleNamespace(inbox_dir=tmp_path, snapshots_dir=tmp_path, runs_dir=tmp_path)
    daily, weekly = daily_review(day, paths).split("\n\n")
    assert daily.startswith("每日檢討（") and weekly == "每週檢討：這次沒有算出來（ValueError）。"


def test_a_failure_leaves_a_note_instead_of_stopping_the_run(tmp_path):
    day = SimpleNamespace(journal=None, dp=None, panel=None, rules={}, universe={})
    paths = SimpleNamespace(inbox_dir=tmp_path, snapshots_dir=tmp_path, runs_dir=tmp_path)
    assert daily_review(day, paths).startswith("每日檢討：這次沒有算出來")


def test_the_notices_put_the_newest_day_first_and_add_the_week_once_it_is_complete(tmp_path):
    days = _week1()
    path = tmp_path / "reviews" / "2026-10-30.md"
    text = review_text(days, NAMES) + "\n\n" + week_text([], [], NAMES)
    [(title, message, level)] = review_notices(text, path, date(2026, 10, 30))
    assert title == "每日檢討（截至 10/30）" and level == "info"
    lines = message.splitlines()
    assert [x[:7] for x in lines[:4]] == ["- 10/30", "- 10/29", "- 10/28", "- 10/27"] and lines[-1] == f"檔案：{path}"
    weekly = week_text(*review_weeks(days, CAL), NAMES)
    daily_note, week_note = review_notices(review_text(days, NAMES) + "\n\n" + weekly, None, date(2026, 10, 30))
    assert week_note[0] == "每週檢討" and week_note[1].startswith("- 第 1 週 10/27–10/30")
    assert "檔案" not in daily_note[1]                           # nothing saved, nothing to point at
    assert review_notices("每日檢討：這次沒有算出來（KeyError）。", None, D) == \
        [("每日檢討（截至 10/28）", "每日檢討：這次沒有算出來（KeyError）。", "warning")]


def test_the_evening_run_saves_the_review_and_sends_it(tmp_path, quiet_notifications):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    rd.run_prelim(D, paths, fixture_fetchers(frame, taiex), NOW)
    saved = paths.runs_dir / "reviews" / "2026-10-27.md"
    body = saved.read_text(encoding="utf-8")
    assert "每日檢討" in body and "- 10/27：淨值" in body and "10/28 交易日" in body
    [(level, title, message)] = [n for n in quiet_notifications if n[1] == "每日檢討（截至 10/27）"]
    assert level == "info" and message.startswith("- 10/27：淨值") and message.endswith(f"檔案：{saved}")
    assert not any(n[1] == "每週檢討" for n in quiet_notifications)


def test_a_review_that_cannot_be_saved_leaves_the_run_alone(tmp_path, quiet_notifications):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    shutil.rmtree(paths.runs_dir / "reviews", ignore_errors=True)
    (paths.runs_dir / "reviews").write_text("a file where the folder would go", encoding="utf-8")
    out = rd.run_prelim(D, paths, fixture_fetchers(frame, taiex), NOW)
    assert out.status == "ok"
    [(level, title, message)] = [n for n in quiet_notifications if n[1] == "每日檢討（截至 10/27）"]
    assert "檔案" not in message


def test_the_evening_packet_carries_the_review_of_the_day_before(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    from agent.day import prepare_day
    runner = FakeRunner([ok(decision_for(prepare_day(D, paths, fixture_fetchers(frame, taiex), NOW)))])
    rd.run_prelim(D, paths, fixture_fetchers(frame, taiex), NOW, runner=runner, llm=True)
    packet = runner.calls[0]["user_input"]
    assert "每日檢討" in packet and "- 10/27：淨值" in packet and "送出程式版" in packet
    assert "每週檢討：還沒有結算完成的一週" in packet


# The Saturday review (11/1): the week a day early, after the US Friday close, with where we stand and the US week.

def _board(day="2026-10-30"):
    """The student group's top 7 and us at 298th of 335 (day 4), and a society team that must not count."""
    rows = [{"team": f"TEAM_{i}", "group": "student", "group_rank": i, "cum_return": c}
            for i, c in enumerate((0.5, 0.15, -0.01, -0.11, -0.22, -0.22, -0.3), 1)]
    rows += [{"team": "TEAM_X", "group": "society", "group_rank": 1, "cum_return": 9.0},
             {"team": "TEAM_11291", "group": "student", "group_rank": 298, "cum_return": -3.872}]
    return {"context": {"team": {"id": 210, "name": "TEAM_11291", "group": "student"}},
            "meta": {"date": day, "day": 4, "groups": {"student": 335, "society": 102}}, "results": rows}


def test_the_rank_line_says_where_we_stand_and_what_the_rule_makes_of_it():
    near = RankState("near", 1.214, 961_279_817.0, 997_800_000.0, 0.007, 20, None)
    assert rank_line(near, _board(), date(2026, 11, 2)) == (
        "- 名次（10/30 收盤）：學生組第 298 名／335 隊，我們 -3.87%，第 6 名 -0.22%，差 3.65 個百分點；"
        "照現行名次規則，11/02 那天 z +1.21：接近門檻，維持原策略")


def test_the_rank_line_names_the_mode_or_why_there_is_none():
    lag = RankState("lag", 2.03, 1.0, 1.06, 0.007, 20, None)
    assert rank_line(lag, _board(), date(2026, 11, 9)).endswith("照現行名次規則，11/09 那天 z +2.03：明顯落後，進入落後模式")
    lead = RankState("lead", -1.4, 1.06, 1.0, 0.007, 20, None)
    assert rank_line(lead, _board(), date(2026, 11, 9)).endswith("z -1.40：領先有餘裕，進入領先模式")
    stale = RankState("near", None, None, None, None, 20, "排行榜還停在 2026-10-29（應為 2026-10-30），維持原策略")
    assert rank_line(stale, _board(), date(2026, 11, 2)).endswith(
        "差 3.65 個百分點；名次規則：排行榜還停在 2026-10-29（應為 2026-10-30），維持原策略")
    off = RankState("off", None, None, None, None, 24, None)
    assert rank_line(off, None, date(2026, 10, 28)) == "- 名次：排行榜讀不到；名次規則還沒啟用"


def _series(sym, closes, last=date(2026, 10, 30)):
    """Daily closes on the weekdays up to `last`, oldest first."""
    days = [d for d in (last - timedelta(days=k) for k in range(14)) if d.weekday() < 5][:len(closes)][::-1]
    return YahooSeries(sym, days, list(closes), list(closes), [0] * len(closes))


SOX = _series("^SOX", [90.0, 100.0, 101.0, 102.0, 103.0, 104.0, 106.0])      # 10/22 … 10/30; 10/23 closes the week before
IXIC = _series("^IXIC", [200.0, 200.0, 199.0, 198.0, 197.0, 196.0, 194.0])
TSM = _series("TSM", [300.0] * 6 + [303.0])


def test_the_us_line_gives_each_index_its_week_and_its_last_day():
    assert us_week_line({"TSM": TSM, "^IXIC": IXIC, "^SOX": SOX}) == (
        "- 美股：費半本週 +6.00%（10/30 +1.92%）、那斯達克本週 -3.00%（10/30 -1.02%）、台積電 ADR 本週 +1.00%（10/30 +1.00%）")


def test_the_us_line_leaves_out_what_could_not_be_fetched():
    assert us_week_line({"TSM": TSM}) == "- 美股：台積電 ADR 本週 +1.00%（10/30 +1.00%）"
    assert us_week_line({}) == "- 美股：這次抓不到資料"
    short = YahooSeries("^SOX", [date(2026, 10, 29), date(2026, 10, 30)], [100.0, 101.0], [100.0, 101.0], [0, 0])
    assert us_week_line({"^SOX": short}) == "- 美股：費半 10/30 +1.00%（本週缺資料）"


def test_the_saturday_review_has_a_file_of_its_own(tmp_path):
    path = save_review("每日檢討：…", tmp_path, date(2026, 11, 2), date(2026, 10, 30), weekly=True)
    assert path == tmp_path / "reviews" / "2026-10-30-week.md"
    assert path.read_text(encoding="utf-8").startswith("# 週檢討（截至 10/30，週六清晨產生，含週五美股收盤）\n\n每日檢討：…")


def test_the_saturday_review_saves_the_week_and_sends_it_without_a_version(tmp_path, quiet_notifications):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    journal = (paths.memory_dir / "journal.jsonl").read_text(encoding="utf-8")
    outbox = sorted(paths.outbox_dir.iterdir())
    quiet_notifications.clear()                              # day 1's evening run sent its own
    seen = []

    def us_week(symbols, store, today):
        seen.append((tuple(symbols), today))
        return {"TSM": TSM}

    out = rd.run_review(paths, replace(fixture_fetchers(frame, taiex), us_week=us_week), NOW)
    assert out.status == "ok" and out.dplan_path is None and out.trade_date == D
    saved = paths.runs_dir / "reviews" / "2026-10-27-week.md"
    body = saved.read_text(encoding="utf-8")
    assert "- 10/27：淨值" in body and "每週檢討" in body and "- 名次：排行榜讀不到；名次規則還沒啟用" in body
    assert body.rstrip().endswith("- 美股：台積電 ADR 本週 +1.00%（10/30 +1.00%）")
    [(level, title, message)] = [n for n in quiet_notifications if n[1] == "每週檢討"]
    assert level == "info" and "- 美股：" in message and message.endswith(f"檔案：{saved}")
    assert not any(n[1].startswith("每日檢討") for n in quiet_notifications)    # the evening run sends that one
    assert (paths.memory_dir / "journal.jsonl").read_text(encoding="utf-8") == journal
    assert sorted(paths.outbox_dir.iterdir()) == outbox
    assert seen == [(("^SOX", "^IXIC", "TSM"), NOW.date())]


def test_the_saturday_review_downloads_the_pack_and_reads_the_board(tmp_path, quiet_notifications):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    pack = write_day2_pack(tmp_path, paths, frame, {})
    only_online = tmp_path / "portal_pack.json"
    pack.replace(only_online)
    portal = FakeFlowPortal(pack=only_online, trade_date="2026-10-28", ranking=_board("2026-10-27"))
    out = rd.run_review(paths, fixture_fetchers(frame, taiex), NOW, portal=portal)
    assert out.status == "ok" and (paths.inbox_dir / "DataPack_210_2026-10-28.json").exists()
    assert list((paths.runs_dir / "ranking").glob("*.json")) and portal.submitted == []
    assert (paths.memory_dir / "fills.json").exists()       # Friday's fills, which no evening run reads
    body = (paths.runs_dir / "reviews" / "2026-10-27-week.md").read_text(encoding="utf-8")
    assert "- 名次（10/27 收盤）：學生組第 298 名／335 隊，我們 -3.87%，第 6 名 -0.22%，差 3.65 個百分點；名次規則還沒啟用" in body


def test_a_saturday_without_a_pack_says_so_and_stops(tmp_path, quiet_notifications):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    out = rd.run_review(paths, fixture_fetchers(frame, taiex), datetime(2026, 10, 28, 6, 0, tzinfo=TPE))
    assert out.status == "waiting_datapack" and not (paths.runs_dir / "reviews" / "2026-10-27-week.md").exists()
    [(level, title, message)] = [n for n in quiet_notifications if n[1] == "週檢討沒有產生"]
    assert level == "warning" and "資料包" in message


def test_a_us_fetch_that_fails_leaves_the_saturday_review_standing(tmp_path, quiet_notifications):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})

    def us_week(symbols, store, today):
        raise ValueError("Yahoo changed its format (fixture)")

    out = rd.run_review(paths, replace(fixture_fetchers(frame, taiex), us_week=us_week), NOW)
    assert out.status == "ok"
    body = (paths.runs_dir / "reviews" / "2026-10-27-week.md").read_text(encoding="utf-8")
    assert body.rstrip().endswith("- 美股：這次抓不到資料")
