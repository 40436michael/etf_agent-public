"""Test-only synthetic universe for the baseline and gate tests: TSMC, 40 AI names, 9 defensive, 2 illiquid."""
from datetime import date

from agent.config import load_rules, load_strategy
from agent.features.baselines import BaselineContext
from agent.features.factors import REGIMES, StockFeatures
from agent.ingest.datapack import DataPack
from agent.universe import StockInfo
from tests.dplan_helpers import custom_pack, day1_pack

STRATEGY, RULES = load_strategy(), load_rules()
AI_GROUPS = ["晶圓與封測", "IC 設計", "PCB/CCL/載板", "散熱與電源", "伺服器 ODM", "網通與光通訊", "記憶體",
             "被動元件", "測試介面與設備"]


def make_env():
    uni, feats, prices = {}, {}, {}

    def add(code, ai, group, price, score, raw_beta, vol, adv, sector="半導體", ret20=0.0, limit_up=0):
        uni[code] = StockInfo(code, f"S{code}", "twse", len(uni) + 1, sector, "x", "核心" if ai else "無", group)
        feats[code] = StockFeatures(
            code=code, prev_close=price, beta_1y_raw=raw_beta, beta=0.67 * raw_beta + 0.33, vol20=vol, adv20=adv,
            lot_pct_nav=1000 * price / 1e9, ret5=0.0, ret20=ret20, limit_up_days_5=limit_up, above_ma60=True,
            pe_adj=20.0, raw={}, z={}, scores=dict.fromkeys(REGIMES, score if ai else 0.0), missing=())
        prices[code] = price

    add("2330", True, "晶圓與封測", 1000.0, 0.5, 1.05, 0.25, 5e10)
    for i in range(40):        # 3001 is the best-ranked; every third name is high beta
        add(f"{3001 + i}", True, AI_GROUPS[i % 9], 100.0 + 10 * i, 1.0 - 0.04 * i,
            1.7 if i % 3 == 2 else 1.1, 0.65 if i == 4 else 0.35, 2e8 if i == 1 else 5e8)
    for j in range(9):
        add(f"{2801 + j}", False, "金融" if j < 6 else "電信與公用", 50.0, 0.0, 0.1 + 0.03 * j, 0.15, 5e8,
            sector="金融保險" if j < 6 else "通信網路")
    add("2901", False, "其他", 50.0, 0.0, 0.0, 0.1, 5e6, sector="貿易百貨")
    add("2902", False, "其他", 50.0, 0.0, 0.01, 0.1, 5e6, sector="貿易百貨")
    return uni, feats, prices


def make_ctx(dp: DataPack | None = None, day1: bool = True, regime_changed: bool = False, fail_closed: bool = False,
             holding_days: dict | None = None, trade_date: date = date(2026, 10, 28), drawdown: float = 0.0,
             etfs=(), thesis_broken=frozenset()) -> BaselineContext:
    uni, feats, prices = make_env()
    return BaselineContext(dp or day1_pack(), prices, feats, uni, STRATEGY, RULES, holding_days or {}, set(thesis_broken),
                           list(etfs), trade_date, day1, regime_changed, fail_closed, drawdown)


def held_pack(weights: dict[str, float], cash: float) -> DataPack:
    """A settled pack holding the given NAV weights at the synthetic prices (NAV ≈ 1e9)."""
    _, _, prices = make_env()
    nav = 1e9
    return custom_pack(cash * nav, {c: (int(round(w * nav / prices[c] / 1000)) * 1000, prices[c])
                                    for c, w in weights.items()})


def group_sums(b, uni) -> dict[str, float]:
    out: dict[str, float] = {}
    for c, w in b.weights.items():
        if c != "2330":
            out[uni[c].theme_group] = out.get(uni[c].theme_group, 0.0) + w
    return out
