"""Read-only: can the price factors be timed by their own recent record (factor momentum: Gupta & Kelly 2019,
Ehsani & Linnainmaa 2022) or by the market's state (momentum crashes: Daniel & Moskowitz 2016)? Same data and
signals as signal_ic.py: 150 stocks, Yahoo daily bars, entry at the next day's typical price, 20-day hold.
- an IC20 dated s needs prices to s+21, so on day t the newest known one is dated t-21; the trailing record is
  the mean of the known ICs over the last W days
- timing rules use only what was known on day t
usage: python -I factor_timing.py DATA_DIR UNIVERSE_CSV [OUT_DIR for the IC series]"""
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


def bars(name):
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df[df.v > 0] if name[0].isdigit() else df


cc, tt = {}, {}
for code, info in uni.items():
    df = bars(f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json")
    f = df.a / df.c
    cc[code], tt[code] = df.a, (df.h + df.l + df.c) / 3 * f
C = pd.DataFrame(cc).sort_index()
TP = pd.DataFrame(tt).reindex(C.index)
mkt = bars("_TWII.json").c.reindex(C.index).ffill()
C, TP, mkt = C.iloc[:-1], TP.iloc[:-1], mkt.iloc[:-1]
R = C.pct_change(fill_method=None)


def z(F):
    return F.sub(F.mean(axis=1), axis=0).div(F.std(axis=1), axis=0).clip(-3, 3)


mom60 = (C.shift(5) / C.shift(65) - 1) / R.shift(5).rolling(60).std()
mom20 = C / C.shift(20) - 1
current = 0.5 * z(mom60) + 0.5 * z(mom20)
group = pd.Series({c: uni[c]["theme_group"] for c in C.columns})
gsum = mom20.T.groupby(group).transform("sum").T
gcnt = mom20.notna().T.groupby(group).transform("sum").T
gmom = (gsum - mom20.fillna(0)) / (gcnt - mom20.notna())          # leave-one-out group mean of 20-day returns
gmom[gcnt - mom20.notna() < 3] = np.nan
combo = 0.5 * z(current) + 0.5 * z(gmom)                        # the live blend: group_blend 0.5
mr120 = -(C / C.rolling(120).mean() - 1)                         # the window mean reversion Kronos mimicked
fwd = TP.shift(-21) / TP.shift(-1) - 1
start = C.index[260]
dates = C.index[C.index >= start]
ai = [c for c in C.columns if uni[c]["ai_exposure"] in ("核心", "相關")]


def ic_series(F, cols):
    out = {}
    for d in dates:
        x, y = F.loc[d, cols], fwd.loc[d, cols]
        m = x.notna() & y.notna()
        if m.sum() >= 0.5 * len(cols):
            out[d] = x[m].rank().corr(y[m].rank())
    return pd.Series(out)


def t_of(s, step=20):
    s = s.dropna().iloc[::step]
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s))), len(s)


def known(ic, w):
    """On day t: the mean of the ICs dated t-21-w+1 .. t-21 (all known by t)."""
    return ic.shift(21).rolling(w, min_periods=int(w * 0.8)).mean()


for label, cols in (("all 150", list(C.columns)), ("AI core + related", ai)):
    ics = {k: ic_series(F, cols) for k, F in (("combo", combo), ("current", current), ("group", gmom), ("mr120", mr120))}
    df = pd.DataFrame(ics)
    if len(sys.argv) > 3:
        df.to_csv(Path(sys.argv[3]) / f"ic_{len(cols)}.csv")
    print(f"\n=== {label}: {len(cols)} stocks, IC20 dated {df.index[0].date()} .. {df.index[-1].date()} ({len(df)} days)")
    for k in df:
        t, n = t_of(df[k])
        print(f"  {k:8} mean IC20 {df[k].mean():+.3f} (t {t:.1f}, n {n})")
    print("  does a factor's known record predict its next IC20? corr(trailing mean, next IC), every 20th day")
    for k in ("combo", "current", "group", "mr120"):
        row = []
        for w in (20, 60, 120):
            tm = known(df[k], w)
            s = pd.concat([tm, df[k]], axis=1).dropna().iloc[::20]
            r = s.iloc[:, 0].corr(s.iloc[:, 1])
            row.append(f"W{w} {r:+.2f} (n {len(s)})")
        print(f"    {k:8} " + "  ".join(row))
    print("  timing rules (mean IC20 of the signal actually used; t on every 20th day):")
    for w in (60, 120):
        tm = known(df["combo"], w)
        use = df["combo"].where(tm > 0, df["mr120"])
        half = df["combo"].where(tm > 0, 0.5 * df["combo"] + 0.5 * df["mr120"])
        off = df["combo"].where(tm > 0, 0.0)
        for name, s in (("combo, switch to mr120 when its record < 0", use),
                        ("combo, half mr120 when its record < 0", half),
                        ("combo, factor off (IC 0) when its record < 0", off)):
            t, n = t_of(s[tm.notna()])
            print(f"    W{w:<3} {name:46} {s[tm.notna()].mean():+.3f} (t {t:.1f}); static combo "
                  f"{df['combo'][tm.notna()].mean():+.3f}; days with record < 0: {(tm < 0).mean():.0%}")
    m60 = mkt / mkt.shift(60) - 1
    vol60 = mkt.pct_change().rolling(60).std() * np.sqrt(252)
    print("  combo IC20 by market state on the day (Daniel-Moskowitz):")
    for name, mask in (("TAIEX 60d return < 0", m60 < 0), ("TAIEX 60d return >= 0", m60 >= 0),
                       ("TAIEX 60d vol top third", vol60 >= vol60[dates].quantile(2 / 3)),
                       ("TAIEX 60d vol bottom two thirds", vol60 < vol60[dates].quantile(2 / 3))):
        s = df["combo"][mask.reindex(df.index).fillna(False)]
        print(f"    {name:32} n {len(s):3}  combo {s.mean():+.3f}  mr120 {df['mr120'][s.index].mean():+.3f}")
    q = df.groupby(df.index.to_period("Q")).mean()
    print("  by quarter (combo / current / group / mr120): " + "; ".join(
        f"{p} {r.combo:+.2f}/{r.current:+.2f}/{r.group:+.2f}/{r.mr120:+.2f}" for p, r in q.iterrows()))
