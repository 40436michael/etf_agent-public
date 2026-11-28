import math
from datetime import date, datetime
from pathlib import Path

from agent.dplan.assemble import build_dplan
from agent.dplan.model import PlanInputs, RunMeta, TickerPlan
from agent.dplan.templates import off_list_inference, program_market_view, receivable_inference, stock_inference
from agent.features.factors import StockFeatures
from agent.features.facts import account_fact, build_sources, market_facts, regime_fact, revenue_source, stock_fact
from agent.features.regime import RegimeResult
from agent.ingest.intl import IntlQuote
from agent.ingest.market import MarketDay
from agent.ingest.snapshots import Snapshot
from agent.ingest.taifex import FuturesNight
from agent.timeutil import TPE
from agent.universe import StockInfo
from tests.dplan_helpers import RULES, T0, custom_pack
from tests.llm_helpers import day2  # noqa: F401  (fixture)

D = date(2026, 10, 22)
INFO = StockInfo("2330", "台積電", "twse", 1, "半導體", "晶圓代工", "核心", "晶圓與封測")


def feats(code: str = "2330", **kw) -> StockFeatures:
    base = dict(code=code, prev_close=2385.0, beta_1y_raw=1.05, beta=1.03, vol20=0.28, adv20=6.5e10,
                lot_pct_nav=0.0024, ret5=-0.02, ret20=0.03, limit_up_days_5=0, above_ma60=True, pe_adj=27.65,
                raw={"sue": 0.4, "yoy3m": 0.51, "accel": 0.15, "high12": 1.0, "flow_trust": 0.02,
                     "flow_foreign": -0.18, "momentum_mid": 1.2, "catalyst": 0.0},
                z={}, scores={"risk_on": 0.5, "neutral": 0.4, "risk_off": 0.3}, missing=())
    base.update(kw)
    return StockFeatures(**base)


def snap(key: str, day: date, authority: str = "twse") -> Snapshot:
    return Snapshot(key, f"https://example.test/{key}", authority, datetime(day.year, day.month, day.day, 18, 30, tzinfo=TPE),
                    datetime(2026, 10, 23, 9, 0, tzinfo=TPE), "0" * 64, Path("x"))


def test_stock_fact_values_are_finite_numbers():
    f = stock_fact(feats(), INFO, ("twse.stock_day_all",))
    assert f.key == "stk.2330" and 5 <= len(f.statement) <= 500
    assert f.values["close"] == 2385.0 and all(isinstance(v, float) and math.isfinite(v) for v in f.values.values())


def test_stock_fact_marks_missing_revenue():
    raw = dict(feats().raw, sue=None, yoy3m=None, accel=None, high12=None)
    f = stock_fact(feats(raw=raw, missing=("revenue",)), INFO, ("twse.stock_day_all",))
    assert not any(k.startswith("rev_") for k in f.values) and "缺值" in f.statement


def test_build_sources_groups_endpoints():
    dp = custom_pack(1e8, {"2330": (1000, 2385.0)})
    src = build_sources([snap("twse.t86.20261020", date(2026, 10, 20)), snap("twse.t86.20261021", date(2026, 10, 21)),
                         snap("twse.t86.20261022", D)], dp, RULES)
    assert set(src) == {"twse.t86", "datapack"}
    assert src["twse.t86"].content_as_of == datetime(2026, 10, 22, 18, 30, tzinfo=TPE)
    assert src["datapack"].url == RULES["datapack_source"]["url"]


def test_market_facts_and_account():
    m = MarketDay(D, 46041.43, -0.01805, 247, 756, -81_582_101_452.0, 381.69)
    intl = {"^SOX": IntlQuote("^SOX", D, 10731.98, 11505.56, -0.0672), "TSM": IntlQuote("TSM", D, 300.0, 310.0, -0.0323)}
    txf = FuturesNight(date(2026, 10, 23), 46234.0, 46700.0, 0.0101)
    facts = market_facts(m, intl, txf, {"taiex": "twse.fmtqik", "breadth": "twse.mi_index", "foreign": "twse.bfi82u",
                                        "otc": "tpex.index", "intl": "vendor.yahoo_intl", "futures": "taifex.daily_fut"})
    assert {"mkt.tw", "mkt.flows", "mkt.us", "mkt.futures"} <= set(facts)
    assert facts["mkt.tw"].values["taiex_close"] == 46041.43
    acct = account_fact(custom_pack(1e8, {"2330": (1000, 2385.0)}))
    assert acct.key == "acct" and acct.source_keys == ("datapack",)


def test_templates_lengths_and_counter_evidence():
    inf = stock_inference("2330", INFO, feats(), 3, "tsmc", 0.21, "ADD", "stk.2330")
    assert 20 <= len(inf.logic) <= 1000 and inf.fact_keys == ("stk.2330",)
    calm = RegimeResult("risk_on", 3, {"taiex_trend": 1, "otc_5d": 1, "volatility": 1, "foreign_fx": 0,
                                       "sox_5d": 0, "breadth_5d": 0}, {})
    mv = program_market_view(calm, "risk_on", "aggressive", ("mkt.tw",))
    assert mv.counter_evidence is None and 20 <= len(mv.logic) <= 1000 and mv.regime == "risk_on"
    mixed = RegimeResult("risk_on", 2, dict(calm.signals, sox_5d=-1), {})
    assert "費半" in program_market_view(mixed, "risk_on", "aggressive", ("mkt.tw",)).counter_evidence
    assert receivable_inference(("6669",)).fact_keys == ("acct",)


def test_program_plan_stays_within_targets():
    holdings = {f"{1100 + i}": (10_000, 100.0) for i in range(24)}
    dp = custom_pack(5e7, holdings)
    prices = {c: 100.0 for c in holdings} | {"2330": 2385.0}
    infos = {c: StockInfo(c, c, "twse", i + 1, "半導體", "x", "核心", "晶圓與封測") for i, c in enumerate(holdings)}
    snaps = [snap("twse.stock_day_all", D), snap("twse.fmtqik.202610", D), snap("twse.bfi82u.20261022", D)]
    sources = build_sources(snaps, dp, RULES)
    facts = {"acct": account_fact(dp)}
    facts |= market_facts(MarketDay(D, 46041.43, -0.018, 247, 756, -8e10, None), {}, None,
                          {"taiex": "twse.fmtqik", "breadth": "twse.fmtqik", "foreign": "twse.bfi82u",
                           "otc": "twse.fmtqik", "intl": "twse.fmtqik", "futures": "twse.fmtqik"})
    infs, plans = {}, {}
    for i, c in enumerate(list(holdings) + ["2330"]):
        info = INFO if c == "2330" else infos[c]
        facts[f"stk.{c}"] = stock_fact(feats(c, prev_close=prices[c]), info, ("twse.stock_day_all",))
        target = 0 if i < 3 else (20_000 if c == "2330" else 10_000)
        action = "SELL_ALL" if target == 0 else ("BUY" if c == "2330" else "HOLD")
        infs[f"inf.{c}"] = stock_inference(c, info, feats(c), i + 1, "core", 0.01, action, f"stk.{c}")
        plans[c] = TickerPlan(c, target, (f"inf.{c}",))
    mv = program_market_view(RegimeResult("neutral", 0, dict.fromkeys(("taiex_trend", "otc_5d", "volatility",
                             "foreign_fx", "sox_5d", "breadth_5d"), 0), {}), "neutral", "neutral", tuple(
                             k for k in facts if k.startswith("mkt.")))
    doc = build_dplan(PlanInputs(dp, prices, plans, facts, sources, infs, mv,
                                 RunMeta("other", "factor-baseline-v2.4", T0, "git:abc1234")), RULES)
    assert len(doc["observations"]) <= 60 and len(doc["sources"]) <= 30


def test_regime_inputs_are_one_observation_each_cited_to_its_feed():
    raw = {"taiex_vs_ma20": 0.0123, "ma20_slope": 85.0, "otc_5d": 0.0085, "sox_5d": 0.031, "vol20_pct": 0.35,
           "foreign_5d": 5.123e10, "twd_5d": -0.003, "breadth_5d": 0.52}
    src = {"taiex": "twse.fmtqik", "breadth": "twse.mi_index", "foreign": "twse.bfi82u", "otc": "tpex.index"}
    every = {"twse.fmtqik", "twse.mi_index", "twse.bfi82u", "tpex.index", "vendor.yahoo_intl.SOX",
             "vendor.yahoo_intl.TWD_X"}
    f = regime_fact(raw, D, src, every)
    assert f.key == "mkt.regime" and set(f.source_keys) == every and len(f.statement) <= 500
    for text in ("10/22", "距 20 日均線 +1.23%，均線上揚", "櫃買指數 5 日 +0.85%", "費半 5 日 +3.10%",
                 "外資 5 日合計買超 512.3 億元", "美元兌新台幣 5 日 -0.30%", "上漲家數占比 52.0%", "第 35 百分位"):
        assert text in f.statement
    assert f.values["sox_5d_pct"] == 3.1 and f.values["foreign_5d_100m"] == 512.3 and f.values["vol20_pctile"] == 35
    # a feed missing today leaves its value out: the panel would only hold an older one
    thin = regime_fact(dict(raw, foreign_5d=-1.5e10, otc_5d=None), D, src, every - {"vendor.yahoo_intl.SOX"})
    assert "費半" not in thin.statement and "櫃買" not in thin.statement and "賣超 150.0 億元" in thin.statement
    assert not {"vendor.yahoo_intl.SOX", "tpex.index"} & set(thin.source_keys) and "sox_5d_pct" not in thin.values
    assert regime_fact(dict.fromkeys(raw), D, src, every) is None


def test_off_list_inference_cites_account():
    inf = off_list_inference(("2049",))
    assert inf.key == "inf.off_list" and inf.fact_keys == ("acct",) and "2049" in inf.logic
    assert 20 <= len(inf.logic) <= 1000


def test_revenue_sources_keep_their_market_page():
    at = datetime(2026, 10, 12, 18, 0, tzinfo=TPE)
    snaps = [Snapshot(f"mops.revenue.{p}.202609", f"https://mops.test/{p}", "mops", at, at, "x", Path("x"))
             for p in ("sii0", "otc0")]
    sources = build_sources(snaps, custom_pack(1e8, {}), RULES)
    assert {"mops.revenue.sii0", "mops.revenue.otc0"} <= set(sources)
    ky = StockInfo("3661", "世芯-KY", "twse", 1, "半導體", "IC 設計", "核心", "IC 設計")
    assert revenue_source(INFO) == "mops.revenue.sii0" and revenue_source(ky) == "mops.revenue.sii1"


def test_inference_text_matches_the_decision_and_reads_plainly():
    """10/27: the text said 3.03% where the decision said 3.41% (the field is the lot midpoint that makes the official
    formula land on whole lots), "下跌 -3.8%" was a double negative, and 2330 read as "not in the AI range"."""
    from dataclasses import replace
    inf = stock_inference("3443", INFO, feats(), 5, "core", 0.0341, "BUY", "stk.3443", filled_weight=0.0303)
    assert "目標權重 3.41%（取整成整張後約 3.03%）" in inf.logic
    down = stock_inference("3443", INFO, replace(feats(), ret20=-0.038), 5, "core", 0.0341, "BUY", "stk.3443")
    assert down.counter_evidence == "近 20 日下跌 3.8%"
    tsmc = stock_inference("2330", INFO, feats(), None, "tsmc", 0.1982, "BUY", "stk.2330")
    assert "不參與 AI 綜合排名" in tsmc.logic and "不在 AI 排名範圍" not in tsmc.logic


def test_internal_fact_keys_never_reach_the_dplan_prose():
    """10/27 Claude wrote 「依stk.3661」 into I15: readers of the D-Plan know O15, not our fact keys."""
    from agent.dplan.assemble import readable_text
    ids = {"stk.3661": "O15", "mkt.us": "O3", "mkt.us_ai": "O4", "acct": "O7"}
    assert readable_text("依stk.3661，綜合分數+1.30排第1；mkt.us與mkt.us_ai偏多，acct現金100%", ids) == \
        "依O15，綜合分數+1.30排第1；O3與O4偏多，O7現金100%"
    assert readable_text("參考 evt.calls 的法說日期，費半+2.82%", ids) == "參考的法說日期，費半+2.82%"
    assert readable_text(None, ids) is None


def test_the_day_backs_its_regime_numbers_with_a_fact(day2):
    day, _ = day2
    f = day.facts["mkt.regime"]
    assert f.source_keys and all(k in day.sources for k in f.source_keys)
    assert "加權指數距 20 日均線" in f.statement and f.values["taiex_vs_ma20_pct"] == round(day.regime.raw["taiex_vs_ma20"] * 100, 4)
