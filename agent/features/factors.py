"""Per-stock features and factor scores (design §6.3). z-scores are computed inside the 90 AI candidates only;
missing raw values score z = 0 (the cross-sectional mean) and are listed in `missing`."""
import math
import statistics
from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from agent.features.history import History
from agent.features.risk_stats import adv20, beta, blended_beta, daily_returns, vol20
from agent.ingest.exrights import ExRight
from agent.ingest.flows import InstFlow
from agent.ingest.revenue import latest_available_month
from agent.universe import StockInfo

REGIMES = ("risk_on", "neutral", "risk_off")
REVENUE_KEYS = ("sue", "yoy3m", "accel", "high12")
FACTOR_KEYS = REVENUE_KEYS + ("flow_trust", "flow_foreign", "momentum_mid", "catalyst", "eps_sue", "sbl_short")
FINANCIAL_SECTOR = "金融保險"
LIMIT_UP = 0.095


@dataclass(frozen=True)
class StockFeatures:
    code: str
    prev_close: float | None
    beta_1y_raw: float | None
    beta: float | None
    vol20: float | None
    adv20: float | None
    lot_pct_nav: float | None
    ret5: float | None
    ret20: float | None
    limit_up_days_5: int
    above_ma60: bool | None
    pe_adj: float | None
    raw: dict[str, float | None]
    z: dict[str, float]
    scores: dict[str, float]
    missing: tuple[str, ...]


def _shift(y: int, m: int, k: int) -> tuple[int, int]:
    total = y * 12 + (m - 1) - k
    return total // 12, total % 12 + 1


def revenue_factors(panel: pd.DataFrame, code: str, asof: date, available_day: int) -> dict[str, float | None]:
    out: dict[str, float | None] = dict.fromkeys(REVENUE_KEYS)
    if panel is None or panel.empty or code not in panel.columns:
        return out
    col = panel[code]
    y, m = latest_available_month(asof, available_day)
    if asof.day < available_day:            # last month is being filed: a stock that has filed uses it
        filed = _shift(y, m, -1)
        if filed in col.index and pd.notna(col.loc[filed]):
            y, m = filed

    def rev(k: int) -> float | None:
        key = _shift(y, m, k)
        if key not in col.index:
            return None
        v = col.loc[key]
        return None if pd.isna(v) else float(v)

    def yoy(k: int) -> float | None:
        a, b = rev(k), rev(k + 12)
        return a / b - 1 if a is not None and b else None

    def yoy3m(k: int) -> float | None:
        now = [rev(k + i) for i in range(3)]
        then = [rev(k + 12 + i) for i in range(3)]
        if None in now or None in then or sum(then) <= 0:
            return None
        return sum(now) / sum(then) - 1

    out["yoy3m"] = yoy3m(0)
    prev3 = yoy3m(3)
    out["accel"] = out["yoy3m"] - prev3 if out["yoy3m"] is not None and prev3 is not None else None
    last12 = [rev(k) for k in range(1, 13)]
    if rev(0) is not None and None not in last12:
        out["high12"] = 1.0 if rev(0) >= max(last12) else 0.0
    past = [yoy(k) for k in range(1, 13)]
    if yoy(0) is not None and None not in past:
        sd = statistics.stdev(past)
        out["sue"] = (yoy(0) - statistics.mean(past)) / sd if sd > 0 else None
    return out


def momentum_mid(adj: pd.Series) -> float | None:
    """(P[t−5] ÷ P[t−65] − 1) ÷ stdev of the 60 daily returns from t−64 to t−5."""
    s = adj.dropna().astype(float)
    if len(s) < 66:
        return None
    sd = float(s.pct_change().iloc[-65:-5].std(ddof=1))
    if not sd > 0:
        return None
    return (float(s.iloc[-6]) / float(s.iloc[-66]) - 1) / sd


def group_returns(returns: dict[str, float | None], groups: dict[str, str], min_others: int) -> dict[str, float | None]:
    """Each stock's theme-group return: the mean over the other members with a return, None with fewer than
    `min_others` of them."""
    out = {}
    for c, g in groups.items():
        others = [r for d, r in returns.items() if d != c and groups.get(d) == g and r is not None]
        out[c] = statistics.fmean(others) if len(others) >= min_others else None
    return out


def sbl_short_ratio(sbl: pd.DataFrame | None, close: pd.DataFrame, value: pd.DataFrame, asof: date, window: int,
                    min_days: int) -> dict[str, float | None]:
    """SBL short sales over the `window` trading days before `asof` ÷ the average daily volume (shares) of those days
    (research 2026-10-31: the higher, the worse the next 20 days). A day late, as in the research, which also keeps
    the evening run off a table that may not be out yet. None for a stock with fewer than `min_days` of those days."""
    if sbl is None or sbl.empty:
        return {}
    days = [d for d in close.index if d < asof][-window:]
    stored = [d for d in days if d in sbl.index]
    out: dict[str, float | None] = {}
    for code in close.columns:
        sold = sbl.loc[stored, code].dropna() if code in sbl.columns else pd.Series(dtype=float)
        shares = (value.loc[days, code] / close.loc[days, code]).dropna() if code in value.columns else pd.Series()
        ok = len(sold) >= min_days and len(shares) >= min_days and shares.mean() > 0
        out[code] = float(sold.mean() * window / shares.mean()) if ok else None
    return out


def flow_factors(flows: list[dict[str, InstFlow]], close: pd.DataFrame, value: pd.DataFrame,
                 listed_top50: set[str]) -> dict[str, dict[str, float | None]]:
    """Ten-day net buying value (shares × that day's close) ÷ 20-day average traded value."""
    out = {}
    for code in close.columns:
        if not flows:
            out[code] = {"flow_trust": None, "flow_foreign": None}
            continue
        trust = foreign = 0.0
        seen = False
        for day in flows:
            f = day.get(code)
            if f is None:
                continue
            px = close[code].loc[[d for d in close.index if d <= f.day]].dropna()
            if px.empty:
                continue
            seen = True
            trust += f.trust_net_shares * float(px.iloc[-1])
            foreign += f.foreign_net_shares * float(px.iloc[-1])
        adv = adv20(value[code])
        ok = seen and adv
        out[code] = {"flow_trust": trust / adv if ok else None,
                     "flow_foreign": foreign / adv if ok and code in listed_top50 else None}
    return out


def zscores(raw: dict[str, float | None], codes: list[str], winsor: float = 3.0) -> dict[str, float]:
    vals = {c: raw.get(c) for c in codes if raw.get(c) is not None and math.isfinite(raw.get(c))}
    out = dict.fromkeys(codes, 0.0)
    if len(vals) < 3:
        return out
    mean, sd = statistics.fmean(vals.values()), statistics.pstdev(vals.values())
    if not sd > 0:
        return out
    for c, v in vals.items():
        out[c] = max(-winsor, min(winsor, (v - mean) / sd))
    return out


def _pe_adjusted(pe: float | None, code: str, ex_rights: list[ExRight], asof: date) -> float | None:
    if pe is None or pe <= 0:
        return None
    ratio = sum(e.stock_ratio for e in ex_rights if e.code == code and asof - timedelta(days=365) < e.ex_date <= asof)
    return pe * (1 + ratio)


def _top_share(values: dict[str, float], share: float) -> set[str]:
    n = int(len(values) * share)
    return set(sorted(values, key=lambda c: -values[c])[:n]) if n else set()


def factor_weights_for(strategy: dict, asof: date, reported: int) -> dict[str, dict[str, float]]:
    """§6.3: in the earnings season `weight` moves from revenue to earnings_surprise once at least `min_reported`
    AI names have filed; otherwise earnings_surprise weighs nothing."""
    es = strategy["earnings_surprise"]
    w = {f: dict(v) for f, v in strategy["factor_weights"].items()}
    w["earnings_surprise"] = dict.fromkeys(REGIMES, 0)
    if date.fromisoformat(str(es["from"])) <= asof <= date.fromisoformat(str(es["to"])) and reported >= es["min_reported"]:
        for r in REGIMES:
            w["revenue"][r] -= es["weight"]
            w["earnings_surprise"][r] = es["weight"]
    return w


def build_features(universe: dict[str, StockInfo], history: History, market_close: pd.Series,
                   revenue_panel: pd.DataFrame, flows: list[dict[str, InstFlow]], pe: dict[str, float | None],
                   ex_rights: list[ExRight], catalysts: list[dict], nav: float, asof: date, strategy: dict,
                   new_buy_candidates: set[str], eps_sue: dict[str, float] | None = None,
                   sbl: pd.DataFrame | None = None) -> dict[str, StockFeatures]:
    rows = [d for d in history.adj_close.index if d <= asof]
    adj, close, value = history.adj_close.loc[rows], history.close.loc[rows], history.value.loc[rows]
    mkt_ret = daily_returns(market_close.loc[[d for d in market_close.index if d <= asof]])
    listed_top50 = {c for c, s in universe.items() if s.market == "twse" and s.list_rank <= strategy["flow"]["foreign_top_n_listed"]}
    flow_raw = flow_factors(flows, close, value, listed_top50)
    sb = strategy.get("sbl") or {"window": 20, "min_days": 16}
    sbl_raw = sbl_short_ratio(sbl, close, value, asof, sb["window"], sb["min_days"])
    ai = [c for c, s in universe.items() if s.is_ai]
    shrink = strategy["beta_shrink"]

    base, raws = {}, {}
    for code, info in universe.items():
        a = adj[code] if code in adj.columns else pd.Series(dtype=float)
        c = close[code] if code in close.columns else pd.Series(dtype=float)
        ret = daily_returns(a.dropna()) if a.notna().sum() > 1 else pd.Series(dtype=float)
        b1y = beta(ret, mkt_ret, 250, 120)
        b120 = beta(ret, mkt_ret, 120, 80)
        prev = float(c.dropna().iloc[-1]) if c.notna().any() else None
        s = a.dropna()
        r5 = float(s.iloc[-1] / s.iloc[-6] - 1) if len(s) >= 6 else None
        r20 = float(s.iloc[-1] / s.iloc[-21] - 1) if len(s) >= 21 else None
        cl = c.dropna()
        above = bool(cl.iloc[-1] > cl.iloc[-60:].mean()) if len(cl) >= 60 else None
        raw = revenue_factors(revenue_panel, code, asof, strategy["revenue_available_day"])
        if info.sector == FINANCIAL_SECTOR:
            raw = dict.fromkeys(REVENUE_KEYS)
        raw |= flow_raw.get(code, {"flow_trust": None, "flow_foreign": None})
        raw["momentum_mid"] = momentum_mid(a)
        raw["catalyst"] = sum(float(k["value"]) for k in catalysts
                              if str(k["code"]) == code and k["from"] <= asof <= k["to"])
        raw["eps_sue"] = (eps_sue or {}).get(code)
        raw["sbl_short"] = sbl_raw.get(code)
        raws[code] = raw
        missing = []
        if all(raw[k] is None for k in REVENUE_KEYS):
            missing.append("revenue")
        if raw["flow_trust"] is None:
            missing.append("flows")
        if raw["momentum_mid"] is None:
            missing.append("momentum")
        if b1y is None and b120 is None:
            missing.append("beta")
        if prev is None:
            missing.append("price")
        base[code] = dict(prev_close=prev, beta_1y_raw=b1y, beta=blended_beta(b1y, b120, shrink),
                          vol20=vol20(ret), adv20=adv20(value[code]) if code in value.columns else None,
                          lot_pct_nav=1000 * prev / nav if prev else None, ret5=r5, ret20=r20,
                          limit_up_days_5=int((ret.iloc[-5:] >= LIMIT_UP).sum()) if len(ret) else 0,
                          above_ma60=above, pe_adj=_pe_adjusted(pe.get(code), code, ex_rights, asof),
                          missing=tuple(missing))

    z = {k: zscores({c: raws[c][k] for c in ai}, ai, strategy["winsorize_z"]) for k in FACTOR_KEYS}
    z["sbl_short"] = {c: -v for c, v in z["sbl_short"].items()}         # more short selling scores lower
    if b := strategy["momentum"]["blend_20d"]:          # re-standardized, so the factor's weight keeps its meaning
        z20 = zscores({c: base[c]["ret20"] for c in ai}, ai, strategy["winsorize_z"])
        z["momentum_mid"] = zscores({c: (1 - b) * z["momentum_mid"][c] + b * z20[c] for c in ai}, ai,
                                    strategy["winsorize_z"])
    for c in ai:
        if base[c]["above_ma60"] is False:
            z["momentum_mid"][c] = 0.0
    m = strategy["momentum"]
    if g := m["group_blend"]:          # the theme group's month, after the average filter: it counts below the average
        zg = zscores(group_returns({c: base[c]["ret20"] for c in ai}, {c: universe[c].theme_group for c in ai},
                                   m["group_min_others"]), ai, strategy["winsorize_z"])
        z["momentum_mid"] = zscores({c: (1 - g) * z["momentum_mid"][c] + g * zg[c] for c in ai}, ai,
                                    strategy["winsorize_z"])

    filt = strategy["filters"]
    hot = _top_share({c: base[c]["ret5"] for c in ai if base[c]["ret5"] is not None}, filt["new_buy_penalty_5d_top_pct"])
    expensive = set()
    for group in {universe[c].theme_group for c in ai}:
        members = {c: base[c]["pe_adj"] for c in ai if universe[c].theme_group == group and base[c]["pe_adj"]}
        expensive |= _top_share(members, filt["valuation_penalty_top_pct"])

    weights = factor_weights_for(strategy, asof, sum(1 for c in ai if raws[c]["eps_sue"] is not None))
    sub = strategy["revenue_subweights"]
    out = {}
    for code in universe:
        zc = {k: (z[k].get(code, 0.0) if code in ai else 0.0) for k in FACTOR_KEYS}
        scores = dict.fromkeys(REGIMES, 0.0)
        if code in ai:
            rev = sum(sub[k] * zc[k] for k in REVENUE_KEYS)
            parts = {"revenue": rev, "flow_trust": zc["flow_trust"], "flow_foreign": zc["flow_foreign"],
                     "momentum_mid": zc["momentum_mid"], "catalyst": zc["catalyst"], "earnings_surprise": zc["eps_sue"],
                     "sbl_short": zc["sbl_short"]}
            penalty = 0.0
            if code in new_buy_candidates:
                penalty += filt["new_buy_penalty_sd"] * (code in hot) + filt["valuation_penalty_sd"] * (code in expensive)
            scores = {r: sum(weights[f][r] * parts[f] for f in parts if f in weights) - penalty for r in REGIMES}
        out[code] = StockFeatures(code=code, raw=raws[code], z=zc, scores=scores, **base[code])
    return out
