"""10/23 milestone smoke run: a day-1 D-Plan from real 10/22 closes, all cash, placeholder weights.

The weights are fixed for the smoke test (TSMC 20% + 21 AI core names at 3.24%); they are not the strategy.
Usage: python scripts/smoke_day1.py
"""
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.config import load_paths, load_rules  # noqa: E402
from agent.dplan.assemble import build_dplan, write_dplan  # noqa: E402
from agent.dplan.model import (Fact, InferenceSpec, MarketViewSpec, PlanInputs, RunMeta, SourceRef,  # noqa: E402
                               TickerPlan)
from agent.dplan.validate import self_check  # noqa: E402
from agent.ingest.datapack import load_datapack  # noqa: E402
from agent.ingest.quotes import fetch_daily_quotes  # noqa: E402
from agent.risk.simulate import lots_for_weight  # noqa: E402
from agent.timeutil import now_tpe  # noqa: E402
from agent.universe import load_universe  # noqa: E402

SOURCE_NAMES = {"twse.stock_day_all": "證交所上市個股日成交（OpenAPI）", "tpex.daily_close": "櫃買中心上櫃收盤行情（OpenAPI）"}


def main() -> int:
    rules, paths, uni = load_rules(), load_paths(), load_universe()
    started = now_tpe()
    quotes, snaps = fetch_daily_quotes(date(2026, 10, 22), paths.snapshots_dir)
    dp = load_datapack(ROOT / "tests" / "fixtures" / "datapack" / "spec_3_2a.json")
    dp = replace(dp, team_id="TEAM_11291", trade_date=date(2026, 10, 27))
    nav = dp.account.nav_tradable

    core = sorted((s for s in uni.values() if s.ai_exposure == "核心" and s.code != "2330"),
                  key=lambda s: (s.market != "twse", s.list_rank))[:21]
    weights = {"2330": 0.20} | {s.code: 0.0324 for s in core}
    prices = {c: quotes[c].close for c in weights}
    caps = rules["weight_cap"]
    targets = {c: lots_for_weight(w, prices[c], nav, cap=caps.get(c, caps["default"])) * 1000
               for c, w in weights.items()}

    sources = {s.key: SourceRef(s.key, s.authority, s.url, s.content_as_of, SOURCE_NAMES[s.key], s.fetched_at)
               for s in snaps}
    sources["datapack"] = SourceRef("datapack", "other", rules["datapack_source"]["url"], dp.generated_at,
                                    rules["datapack_source"]["name"])
    facts = {"acct": Fact("acct", ("datapack",), f"帳戶可交易淨值 {nav:,.0f} 元，全現金、0 檔持股",
                          {"nav_tradable": nav, "cash_ratio": 1.0, "holdings_count": 0})}
    inferences, plans = {}, {}
    for c, w in weights.items():
        info, q = uni[c], quotes[c]
        src = "twse.stock_day_all" if info.market == "twse" else "tpex.daily_close"
        facts[f"stk.{c}"] = Fact(f"stk.{c}", (src,),
                                 f"{c} {info.name} 10/22 收盤 {q.close:g} 元，成交金額 {q.value / 1e8:.1f} 億元",
                                 {"close": q.close, "value_100m": round(q.value / 1e8, 2)})
        inferences[f"inf.{c}"] = InferenceSpec(
            f"inf.{c}", (f"stk.{c}",), f"{c} {info.name}：煙霧測試用的固定權重 {w:.2%}，只驗證流程，不代表策略判斷。", None)
        plans[c] = TickerPlan(c, targets[c], (f"inf.{c}",))
    market_view = MarketViewSpec(("acct",), "煙霧測試：以 10/22 收盤價從全現金建倉，驗證組裝與檢查流程；盤勢暫列中性。",
                                 "neutral", "neutral", None)
    meta = RunMeta("other", "factor-baseline-smoke", started, "git:smoke")

    doc = build_dplan(PlanInputs(dp, prices, plans, facts, sources, inferences, market_view, meta), rules)
    path = write_dplan(doc, paths.runs_dir / "smoke")
    issues = self_check(doc, dp, prices, uni, rules, 0.70, path)
    lo, hi = doc["market_view"]["posture"]["target_cash_pct_range"]
    print(f"issues: {len(issues)}")
    for i in issues:
        print(" ", i.code, i.message)
    print(f"holdings: {len(doc['decisions'])}, estimated cash: {(lo + hi) / 2:.1%}, intent: "
          f"{doc['market_view']['posture']['net_exposure_intent']}")
    print(f"D-Plan: {path}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
