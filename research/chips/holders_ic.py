"""Read-only: does the weekly TDCC shareholder distribution (集保大戶持股) predict returns, and does it add anything
to the live flow and momentum factors? The data of a week (usually its Friday) comes out the next morning, so a
week's numbers sit on the last trading day up to the day after its data date and the entry is the next trading
day's typical price (as in chips_ic.py). ICs are taken only on those days, one per week; t-stats use every 4th week
for the 20-day horizon. Signals: change of the >1000-lot holders' % over 1 and 4 weeks, of the >400-lot % over 4
weeks, the change in the number of holders over 4 weeks, and the >1000-lot % itself.
usage: python -I -X utf8 holders_ic.py PRICE_DIR UNIVERSE_CSV CHIPS_DIR HOLDERS_DIR"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TPE = timezone(timedelta(hours=8))
data, chips, hold = Path(sys.argv[1]), Path(sys.argv[3]), Path(sys.argv[4])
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
weekly = {}
for code, info in uni.items():
    s, inst, h = (finmind("TaiwanDailyShortSaleBalances", code), finmind("TaiwanStockInstitutionalInvestorsBuySell", code),
                  hold / f"{code}.csv")
    if s is None or inst is None or not h.exists():
        continue
    w = pd.read_csv(h)
    if len(w) < 30:
        continue
    weekly[code] = w.assign(date=pd.to_datetime(w.date.astype(str))).set_index("date").sort_index()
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
flow_f = ((FN * Cr).rolling(10, min_periods=8).sum() / adv_val).shift(LAG)
flow_t = ((TN * Cr).rolling(10, min_periods=8).sum() / adv_val).shift(LAG)
sbl20 = (SBL.rolling(20).sum() / adv_sh).shift(LAG)
fwd = {h: TP.shift(-(h + 1)) / TP.shift(-1) - 1 for h in (5, 20)}


def known_on(d):
    """The last trading day up to the morning after data date `d`: the week's numbers are known after its close."""
    before = idx[idx <= d + pd.Timedelta(days=1)]
    return before[-1] if len(before) else None


def weekly_signal(fn):
    out = {}
    for code, w in weekly.items():
        s = fn(w).dropna()
        s.index = [known_on(d) for d in s.index]
        s = s[[d is not None for d in s.index]]
        out[code] = s[~s.index.duplicated(keep="last")]
    return pd.DataFrame(out).reindex(columns=A.columns)


SIG = {
    "big1000 % chg 1w": weekly_signal(lambda w: w.big1000_pct.diff(1)),
    "big1000 % chg 4w": weekly_signal(lambda w: w.big1000_pct.diff(4)),
    "big400 % chg 4w": weekly_signal(lambda w: w.big400_pct.diff(4)),
    "holders chg 4w": weekly_signal(lambda w: w.holders / w.holders.shift(4) - 1),
    "big1000 % level": weekly_signal(lambda w: w.big1000_pct),
}
weeks = sorted(set().union(*[set(S.dropna(how="all").index) for S in SIG.values()]))
dates = [d for d in weeks if d >= idx[130] and d in fwd[20].index and fwd[20].loc[d].notna().sum() > 50]
half = dates[len(dates) // 2]
ai_cols = [c for c in A.columns if uni[c]["ai_exposure"] in ("核心", "相關")]


def ic_series(F, Y, cs):
    out = {}
    for d in dates:
        x, y = F.loc[d, cs] if d in F.index else None, Y.loc[d, cs]
        if x is None:
            continue
        m = x.notna() & y.notna()
        if m.sum() >= 0.6 * len(cs):
            out[d] = x[m].rank().corr(y[m].rank())
    return pd.Series(out, dtype=float)


def tstat(s, step):
    s = s.iloc[::step]
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))


def line(name, s, s5=None):
    t5 = f"; IC5 {s5.mean():+.3f} (t {tstat(s5, 1):.1f})" if s5 is not None else ""
    return (f"  {name:40} IC20 {s.mean():+.3f} (t {tstat(s, 4):.1f}); 1st {s[s.index < half].mean():+.3f}, "
            f"2nd {s[s.index >= half].mean():+.3f}{t5}")


def decile(F, cs):
    """Top 10% by the signal minus the cross-sectional mean, forward 20 days, averaged over the weeks."""
    out = []
    for d in dates:
        x, y = F.loc[d, cs], fwd[20].loc[d, cs]
        m = x.notna() & y.notna()
        if m.sum() < 30:
            continue
        top = x[m] >= x[m].quantile(0.9)
        out.append(y[m][top].mean() - y[m].mean())
    return np.mean(out)


def resid(F, controls, cs):
    out = pd.DataFrame(np.nan, index=dates, columns=cs)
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


print(f"stocks {A.shape[1]} (AI {len(ai_cols)}), {len(dates)} weeks {dates[0].date()} .. {dates[-1].date()}, halves at {half.date()}")
for label, cs in (("all", list(A.columns)), ("AI only", ai_cols)):
    zs = {k: z(v[cs]) for k, v in (("flow_f", flow_f), ("flow_t", flow_t), ("mom", mom), ("sbl20", sbl20))}
    print(f"\n== {label}")
    for k in ("flow_f", "flow_t", "mom", "sbl20"):
        print(line(k + " alone (same weeks)", ic_series(zs[k], fwd[20], cs)))
    for name, S in SIG.items():
        zsig = z(S[cs].reindex(dates))
        s20, s5 = ic_series(zsig, fwd[20], cs), ic_series(zsig, fwd[5], cs)
        corr = {k: pd.Series({d: zsig.loc[d].rank().corr(zs[k].loc[d].rank()) for d in dates}).mean()
                for k in ("flow_f", "flow_t", "mom", "sbl20")}
        print(line(name, s20, s5) + f"; top 10% {decile(zsig, cs) * 100:+.1f}%")
        print(f"  {'':40} rank corr " + ", ".join(f"{k} {v:+.2f}" for k, v in corr.items()))
        r = resid(zsig, [zs["flow_f"], zs["flow_t"], zs["mom"]], cs)
        print(line("  net of flows and momentum", ic_series(r, fwd[20], cs)))
    for wts, nm in (({"flow_t": 0.15, "flow_f": 0.10, "mom": 0.25}, "risk_on"),
                    ({"flow_t": 0.20, "flow_f": 0.15, "mom": 0.10}, "neutral")):
        base = sum(w * zs[k].reindex(dates) for k, w in wts.items())
        print(line(f"flows+momentum ({nm} weights)", ic_series(base, fwd[20], cs)))
        for name in ("big1000 % chg 4w", "holders chg 4w"):
            zsig = z(SIG[name][cs].reindex(dates))
            for w in (-0.10, 0.10):
                print(line(f"  {w:+.2f} z({name})", ic_series(base + w * zsig, fwd[20], cs)))
