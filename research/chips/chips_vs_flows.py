"""Read-only: does securities-lending short selling (借券賣出) add anything to the live flow and momentum factors?
Rebuilds flow_trust / flow_foreign as live (10-day net buying value / 20-day average traded value, from FinMind
institutional data) and the live momentum (with group blend 0.5), then checks the SBL signal's correlation with them,
its IC after removing them (daily cross-sectional regression residual), and a flows + momentum composite with and
without an SBL term. Same method as chips_ic.py: entry at the next day's typical price, one extra day of signal lag.
usage: python -I -X utf8 chips_vs_flows.py PRICE_DIR UNIVERSE_CSV CHIPS_DIR"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TPE = timezone(timedelta(hours=8))
data, chips = Path(sys.argv[1]), Path(sys.argv[3])
uni = {r["code"]: r for r in csv.DictReader(open(sys.argv[2], encoding="utf-8-sig"))}
LAG = 1


def bars(name):
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df[df.v > 0]


def finmind(ds, code):
    f = chips / ds / f"{code}.json"
    if not f.exists():
        return None
    d = pd.DataFrame(json.loads(f.read_text(encoding="utf-8"))["data"])
    return d if len(d) else None


cols = {k: {} for k in ("a", "c", "tp", "val", "sbl", "fn", "tn")}
for code, info in uni.items():
    s, inst = finmind("TaiwanDailyShortSaleBalances", code), finmind("TaiwanStockInstitutionalInvestorsBuySell", code)
    if s is None or inst is None:
        continue
    df = bars(f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json")
    f = df.a / df.c
    cols["a"][code], cols["c"][code], cols["tp"][code] = df.a, df.c, (df.h + df.l + df.c) / 3 * f
    cols["val"][code] = df.c * df.v
    cols["sbl"][code] = s.set_index(pd.to_datetime(s.date)).SBLShortSalesShortSales * 1.0
    net = inst.assign(net=inst.buy - inst.sell).pivot_table(index="date", columns="name", values="net", aggfunc="sum")
    net.index = pd.to_datetime(net.index)
    cols["fn"][code] = net.get("Foreign_Investor", pd.Series(0.0, index=net.index)).fillna(0)
    cols["tn"][code] = net.get("Investment_Trust", pd.Series(0.0, index=net.index)).fillna(0)
A = pd.DataFrame(cols["a"]).sort_index().iloc[:-1]
idx = A.index
Cr, TP, VAL, SBL, FN, TN = (pd.DataFrame(cols[k]).reindex(idx) for k in ("c", "tp", "val", "sbl", "fn", "tn"))
R = A.pct_change(fill_method=None)
group = pd.Series({c: uni[c]["theme_group"] for c in A.columns})
adv_val = VAL.rolling(20).mean()
adv_sh = (VAL / Cr).rolling(20).mean()


def z(F):
    return F.sub(F.mean(axis=1), axis=0).div(F.std(axis=1), axis=0).clip(-3, 3)


mom60 = (A.shift(5) / A.shift(65) - 1) / R.shift(5).rolling(60).std()
mom20 = A / A.shift(20) - 1
mom = 0.5 * z(0.5 * z(mom60) + 0.5 * z(mom20)) + 0.5 * z(mom20.T.groupby(group).transform("mean").T)
flow_f = (FN * Cr).rolling(10, min_periods=8).sum() / adv_val
flow_t = (TN * Cr).rolling(10, min_periods=8).sum() / adv_val
sbl20 = (SBL.rolling(20).sum() / adv_sh).shift(LAG)
sbl5 = (SBL.rolling(5).sum() / adv_sh).shift(LAG)
flow_f, flow_t = flow_f.shift(LAG), flow_t.shift(LAG)       # T86 is out by 19:30 the same day; lagged here to be safe

fwd = {h: TP.shift(-(h + 1)) / TP.shift(-1) - 1 for h in (5, 20)}
dates = idx[idx >= idx[130]]
half = dates[len(dates) // 2]
ai_cols = [c for c in A.columns if uni[c]["ai_exposure"] in ("核心", "相關")]


def ic_series(F, Y, cs):
    out = {}
    for d in dates:
        x, y = F.loc[d, cs], Y.loc[d, cs]
        m = x.notna() & y.notna()
        if m.sum() >= 0.6 * len(cs):
            out[d] = x[m].rank().corr(y[m].rank())
    return pd.Series(out, dtype=float)


def tstat(s, step):
    s = s.iloc[::step]
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))


def line(name, s):
    return (f"  {name:44} IC20 {s.mean():+.3f} (t {tstat(s, 20):.1f}); 1st {s[s.index < half].mean():+.3f}, "
            f"2nd {s[s.index >= half].mean():+.3f}")


def resid(F, controls, cs):
    out = pd.DataFrame(np.nan, index=F.index, columns=cs)
    for d in dates:
        y = F.loc[d, cs]
        X = pd.concat([c.loc[d, cs] for c in controls], axis=1)
        m = y.notna() & X.notna().all(axis=1)
        if m.sum() < 30:
            continue
        Xm = np.column_stack([np.ones(m.sum()), X[m].values])
        beta, *_ = np.linalg.lstsq(Xm, y[m].values, rcond=None)
        out.loc[d, y[m].index] = y[m].values - Xm @ beta
    return out


print(f"stocks {A.shape[1]} (AI {len(ai_cols)}), dates {dates[0].date()} .. {dates[-1].date()}, halves at {half.date()}")
for label, cs in (("all", list(A.columns)), ("AI only", ai_cols)):
    zs = {k: z(v[cs]) for k, v in (("sbl20", sbl20), ("sbl5", sbl5), ("flow_f", flow_f), ("flow_t", flow_t), ("mom", mom))}
    print(f"\n== {label}")
    corr = {k: pd.Series({d: zs["sbl20"].loc[d].rank().corr(zs[k].loc[d].rank()) for d in dates[::5]}).mean()
            for k in ("flow_f", "flow_t", "mom")}
    print("  rank corr of SBL 20d with: " + ", ".join(f"{k} {v:+.2f}" for k, v in corr.items()))
    for k in ("flow_f", "flow_t", "mom", "sbl20"):
        print(line(k + " alone", ic_series(zs[k], fwd[20], cs)))
    for k in ("sbl20", "sbl5"):
        r = resid(zs[k], [zs["flow_f"], zs["flow_t"], zs["mom"]], cs)
        print(line(f"{k} net of flows and momentum", ic_series(r, fwd[20], cs)))
        s5 = ic_series(r, fwd[5], cs)
        print(f"  {'':44} IC5 {s5.mean():+.3f} (t {tstat(s5, 5):.1f})")
    for wts, nm in (({"flow_t": 0.15, "flow_f": 0.10, "mom": 0.25}, "risk_on"),
                    ({"flow_t": 0.20, "flow_f": 0.15, "mom": 0.10}, "neutral")):
        base = sum(w * zs[k] for k, w in wts.items())
        print(line(f"flows+momentum ({nm} weights)", ic_series(base, fwd[20], cs)))
        for w in (0.05, 0.10, 0.15):
            print(line(f"  - {w:.2f} z(SBL 20d)", ic_series(base - w * zs["sbl20"], fwd[20], cs)))
