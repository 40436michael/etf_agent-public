"""Read-only: zero-shot Kronos forecasts against the simple signals, on nn_ic.py's rows and target (next day's typical
price, hold 20 days). Each FORECAST_CSV comes from kronos_forecast.py; all signals are scored on the same rows.
usage: python -I kronos_ic.py DATA_DIR UNIVERSE_CSV LABEL:CONTEXT=FORECAST_CSV [...]"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
TPE = timezone(timedelta(hours=8))
data = Path(sys.argv[1])
uni = {r["code"]: r for r in csv.DictReader(open(sys.argv[2], encoding="utf-8-sig"))}


def bars(name: str) -> pd.DataFrame:            # nn_ic.py from here to the test mask, unchanged
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df[df.v > 0]


C, TP, V = {}, {}, {}
for code, info in uni.items():
    df = bars(f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json")
    f = df.a / df.c
    C[code], TP[code], V[code] = df.a, (df.h + df.l + df.c) / 3 * f, df.v
C = pd.DataFrame(C).sort_index().iloc[:-1]
TP, V = pd.DataFrame(TP).reindex(C.index), pd.DataFrame(V).reindex(C.index)
R = C.pct_change(fill_method=None)
Y = TP.shift(-21) / TP.shift(-1) - 1
Zr = R.sub(R.mean(axis=1), axis=0).div(R.std(axis=1), axis=0).clip(-4, 4)
lv = np.log(V / V.rolling(60).mean()).clip(-3, 3)
codes, dates = list(C.columns), C.index
cols = {c: i for i, c in enumerate(codes)}
group = pd.Series({c: uni[c]["theme_group"] for c in codes})


def rank01(s: pd.Series) -> pd.Series:
    return s.rank(pct=True) - 0.5


T, D, K = [], [], []
zr, lvv = Zr.to_numpy(), lv.to_numpy()
for t in range(80, len(dates)):
    y = Y.iloc[t]
    target = rank01(y)
    for c in codes:
        j = cols[c]
        if np.isnan(zr[t - 59:t + 1, j]).any() or np.isnan(lvv[t - 19:t + 1, j]).any():
            continue
        T.append(target[c] if not np.isnan(y[c]) else np.nan)
        D.append(dates[t])
        K.append(c)
T, D, K = np.array(T, dtype=np.float32), np.array(D), np.array(K)
te = (D >= pd.Timestamp("2025-11-07")) & ~np.isnan(T)


def daily_ic(pred, mask):
    out = {}
    for d in np.unique(D[mask]):
        m = mask & (D == d)
        if m.sum() >= 80:
            out[d] = pd.Series(pred[m]).rank().corr(pd.Series(T[m]).rank())
    return pd.Series(out).sort_index()


def tstat(s, step):
    s = s.iloc[::step]
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))


def z(F):
    return F.sub(F.mean(axis=1), axis=0).div(F.std(axis=1), axis=0).clip(-3, 3)


def at(F):
    return np.array([F.at[d, k] if d in F.index else np.nan for d, k in zip(D, K)], dtype=np.float64)


mom20 = C / C.shift(20) - 1
mom60 = (C.shift(5) / C.shift(65) - 1) / R.shift(5).rolling(60).std()
current = 0.5 * z(mom60) + 0.5 * z(mom20)
cnt = mom20.notna().T.groupby(group).transform("sum").T
loo = (mom20.T.groupby(group).transform("sum").T - mom20) / (cnt - 1)
cg = 0.5 * z(current) + 0.5 * z(loo)
def reversal(n):                                # far above its own n-bar mean -> bearish, the bars Kronos reads
    return pd.DataFrame({c: -(C[c].dropna() / C[c].dropna().rolling(n).mean() - 1) for c in codes}).reindex(C.index)


base = {"mom20": mom20, "current momentum": current, "group momentum (leave-one-out)": loo,
        "current + group (0.5/0.5)": cg}

print("full test period, every day (should match nn_ic_output.txt):")
full = {}
for name, F in base.items():
    vals = at(F)
    ok = te & ~np.isnan(vals)
    s = full[name] = daily_ic(np.where(np.isnan(vals), 0, vals), ok)
    print(f"  {name:32} IC20 {s.mean():+.3f} (t {tstat(s, 20):.1f}), {len(s)} days")
for n in sorted({int(a.split("=", 1)[0].split(":")[1]) for a in sys.argv[3:]}, reverse=True):
    vals = at(reversal(n))                                       # context only, not one of nn_ic.py's signals
    s = full[f"{n}-day mean reversal"] = daily_ic(vals, te & ~np.isnan(vals))
    print(f"  {f'{n}-day mean reversal':32} IC20 {s.mean():+.3f} (t {tstat(s, 20):.1f}), {len(s)} days")
print("full test period by quarter, every day (only about 3 non-overlapping 20-day windows a quarter):")
for name, s in full.items():
    q = s.groupby(pd.PeriodIndex(s.index, freq="Q")).agg(["mean", "size"])
    print(f"  {name:32} " + ", ".join(f"{p} {r['mean']:+.2f} ({r['size']:.0f}d)" for p, r in q.iterrows()))


def resid_ic(x, o, mask):                       # rank of x with the rank of o regressed out, against the target
    out = {}
    for d in np.unique(D[mask]):
        m = mask & (D == d)
        if m.sum() >= 80:
            rx, ro = pd.Series(x[m]).rank().to_numpy(), pd.Series(o[m]).rank().to_numpy()
            rx, ro = rx - rx.mean(), ro - ro.mean()
            out[d] = pd.Series(rx - (rx @ ro) / (ro @ ro) * ro).rank().corr(pd.Series(T[m]).rank())
    return pd.Series(out).sort_index()


for arg in sys.argv[3:]:
    label, path = arg.split("=", 1)
    label, ctx = label.split(":")
    fc = pd.read_csv(path, dtype={"code": str}, parse_dates=["date"])
    fc["main"] = (fc.A_tpN / fc.A_tp1 + fc.B_tpN / fc.B_tp1) / 2 - 1          # same window as the target
    fc["alt"] = (fc.A_c20 + fc.B_c20) / 2 / fc.last_close - 1
    fc["mainA"], fc["mainB"] = fc.A_tpN / fc.A_tp1 - 1, fc.B_tpN / fc.B_tp1 - 1
    wide = {k: fc.pivot(index="date", columns="code", values=k).reindex(columns=codes) for k in ("main", "alt", "mainA", "mainB")}
    km = wide["main"]
    rev = f"{ctx}-day mean reversal"
    base[rev] = reversal(int(ctx))
    sig = {"Kronos (forecast 20-day return)": km, "Kronos (close in 20 days vs today)": wide["alt"], **base,
           "group + Kronos (0.5/0.5)": 0.5 * z(loo.reindex(km.index)) + 0.5 * z(km),
           "current + group + Kronos (1/3 each)": (z(current.reindex(km.index)) + z(loo.reindex(km.index)) + z(km)) / 3}
    kv = at(km)
    rows = te & ~np.isnan(kv)
    for F in sig.values():
        rows &= ~np.isnan(at(F))
    step = 4                                                     # forecasts every 5 trading days -> 20 days apart
    print(f"\n{label}: {len(np.unique(D[rows]))} days ({D[rows].min().date()}..{D[rows].max().date()}), "
          f"{rows.sum():,} rows, about {rows.sum() / len(np.unique(D[rows])):.0f} stocks a day; t from every 4th day")
    ics = {}
    for name, F in sig.items():
        s = ics[name] = daily_ic(at(F), rows)
        print(f"  {name:36} IC20 {s.mean():+.3f} (t {tstat(s, step):.1f}); days with IC > 0: {(s > 0).mean():.0%}")
    s = resid_ic(kv, at(base[rev]), rows)
    print(f"  {'Kronos with the ' + rev + ' regressed out':36} IC20 {s.mean():+.3f} (t {tstat(s, step):.1f}); "
          f"days with IC > 0: {(s > 0).mean():.0%}")
    for name in ("Kronos (forecast 20-day return)", rev, "current + group (0.5/0.5)"):
        q = ics[name].groupby(pd.PeriodIndex(ics[name].index, freq="Q")).agg(["mean", "size"])
        print(f"  by quarter, {name}: " + ", ".join(f"{p} {r['mean']:+.2f} ({r['size']:.0f}d)" for p, r in q.iterrows()))
    a, b = at(wide["mainA"]), at(wide["mainB"])
    r_ab = pd.Series({d: pd.Series(a[rows & (D == d)]).rank().corr(pd.Series(b[rows & (D == d)]).rank()) for d in np.unique(D[rows])})
    print(f"  sample half A vs half B, mean daily rank corr {r_ab.mean():.2f} -> reliability of the 2-sample average "
          f"{2 * r_ab.mean() / (1 + r_ab.mean()):.2f}")
    for name in ("mom20", "current momentum", "group momentum (leave-one-out)", rev):
        o = at(base[name])
        rc = pd.Series({d: pd.Series(kv[rows & (D == d)]).rank().corr(pd.Series(o[rows & (D == d)]).rank()) for d in np.unique(D[rows])})
        print(f"  rank corr of Kronos with {name}: {rc.mean():+.2f}")
    print(f"  forecast 20-day return across stocks: median {np.nanmedian(kv[rows]):+.1%}, "
          f"10th..90th pct {np.nanpercentile(kv[rows], 10):+.1%}..{np.nanpercentile(kv[rows], 90):+.1%}")
    del base[rev]
