"""Test-only builders for D-Plan inputs (shared by the assembly and validation tests)."""
import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from agent.config import load_rules
from agent.dplan.model import Fact, InferenceSpec, MarketViewSpec, PlanInputs, RunMeta, SourceRef, TickerPlan
from agent.ingest.datapack import Account, DataPack, Holding, load_datapack
from agent.timeutil import TPE

RULES = load_rules()
FIX = Path(__file__).parent / "fixtures"
T0 = datetime(2026, 10, 26, 19, 30, tzinfo=TPE)
QUOTES_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"


def day1_pack() -> DataPack:
    return load_datapack(FIX / "datapack" / "spec_3_2a.json")


def custom_pack(cash: float, holdings: dict[str, tuple[int, float]], team_id: str = "TEAM_11291",
                trade_date: date = date(2026, 10, 28)) -> DataPack:
    """A settled pack whose nav_tradable is consistent with the given holdings {code: (shares, close)}."""
    nav = cash + sum(n * p for n, p in holdings.values())
    hs = tuple(Holding(c, n, 0, p, n * p / nav) for c, (n, p) in holdings.items())
    acct = Account(cash=cash, nav_tradable=nav, aum=nav, receivable_cash=0.0,
                   cash_ratio_tradable=cash / nav, holdings_count=len(hs))
    base = day1_pack()
    return replace(base, team_id=team_id, trade_date=trade_date, as_of_date=date(2026, 10, 27),
                   account=acct, holdings=hs, prev_outcome="executed")


def make_inputs(dp: DataPack, targets: dict[str, int], prev_close: dict[str, float],
                regime: str = "neutral") -> PlanInputs:
    """One close-price fact and one inference per ticker, plus two market facts (one never cited)."""
    sources = {
        "twse.stock_day_all": SourceRef("twse.stock_day_all", "twse", QUOTES_URL,
                                        datetime(2026, 10, 22, 18, 30, tzinfo=TPE), name="上市個股日成交"),
        "datapack": SourceRef("datapack", "other", RULES["datapack_source"]["url"], dp.generated_at,
                              name=RULES["datapack_source"]["name"]),
    }
    facts = {
        "mkt.tw": Fact("mkt.tw", ("twse.stock_day_all",), "加權指數 10/22 收盤 27,000 點（測試資料）",
                       {"taiex_close": 27000.0}, "tw_market"),
        "mkt.unused": Fact("mkt.unused", ("twse.stock_day_all",), "不會被引用的市場事實（測試資料）",
                           {"unused": 1.0}, "tw_market"),
        "acct": Fact("acct", ("datapack",), "帳戶可交易淨值與現金比（資料包）",
                     {"nav_tradable": dp.account.nav_tradable, "cash_ratio": dp.account.cash / dp.account.nav_tradable}),
    }
    for t, p in prev_close.items():
        facts[f"stk.{t}"] = Fact(f"stk.{t}", ("twse.stock_day_all",), f"{t} 前日收盤 {p:g} 元", {"close": p})
    inferences, plans = {}, {}
    for t, shares in targets.items():
        fact_key = f"stk.{t}" if t in prev_close else "acct"
        inferences[f"inf.{t}"] = InferenceSpec(f"inf.{t}", (fact_key,),
                                               f"{t}：依測試權重決定目標部位，數字取自事實清單。", None)
        plans[t] = TickerPlan(t, shares, (f"inf.{t}",))
    market_view = MarketViewSpec(("mkt.tw",), "測試用市場判斷：依盤勢分數採用中性基準組合，沒有額外調整。",
                                 regime, "neutral", None)
    meta = RunMeta("other", "factor-baseline-test", T0, "git:abc1234")
    return PlanInputs(dp, dict(prev_close), plans, facts, sources, inferences, market_view, meta)


def load_example(name: str) -> dict:
    return json.loads((FIX / "dplan" / name).read_text(encoding="utf-8"))
