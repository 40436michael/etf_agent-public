"""Read-only: cross-sectional rank IC of price factors in the 150-stock universe, 3 years of Yahoo daily bars.
Entry at the next day's VWAP proxy (typical price), as fills happen at the day's average price.
usage: python -I factor_ic.py DATA_DIR UNIVERSE_CSV"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TPE = timezone(timedelta(hours=8))
data = Path(sys.argv[1])
uni = {r["code"]: r for r in csv.DictReader(open(sys.argv[2], encoding="utf-8"))}

closes, tps = {}, {}
for code, info in uni.items():
    name = f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json"
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    df = df[df.v > 0]
    f = df.a / df.c
    closes[code] = df.a
    tps[code] = (df.h + df.l + df.c) / 3 * f
C = pd.DataFrame(closes).sort_index()
TP = pd.DataFrame(tps).reindex(C.index)
C = C.iloc[:-1]                     # drop today's partial bar
TP = TP.iloc[:-1]
R = C.pct_change(fill_method=None)

fac = {
    "mom_mid (60d skip5, vol-scaled)": (C.shift(5) / C.shift(65) - 1) / R.shift(5).rolling(60).std(),
    "mom_60_raw": C.shift(5) / C.shift(65) - 1,
    "mom_12_1": C.shift(21) / C.shift(252) - 1,
    "mom_6_1": C.shift(21) / C.shift(126) - 1,
    "mom_20": C / C.shift(20) - 1,
    "ret_5 (reversal if IC<0)": C / C.shift(5) - 1,
    "vol_60 (low-vol if IC<0)": R.rolling(60).std(),
    "dist_52w_high": C / C.rolling(250).max() - 1,
}
fwd = {h: TP.shift(-(h + 1)) / TP.shift(-1) - 1 for h in (5, 20)}      # buy at tomorrow's VWAP, hold h days

start = C.index[260]
print(f"dates {start.date()} .. {C.index[-1].date()}, stocks {C.shape[1]}")
print(f"{'factor':34} {'IC5':>7} {'t':>6} {'IC20':>7} {'t':>6} {'top-dec 5d xs':>14} {'hit':>5}")
for name, F in fac.items():
    out = []
    for h, Y in fwd.items():
        ics = []
        for d in C.index[C.index >= start]:
            x, y = F.loc[d], Y.loc[d]
            m = x.notna() & y.notna()
            if m.sum() >= 80:
                ics.append(x[m].rank().corr(y[m].rank()))
        ics = pd.Series(ics)
        step = h                       # non-overlapping samples for the t-stat
        s = ics.iloc[::step]
        out.append((ics.mean(), s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))))
    xs = []
    for d in C.index[(C.index >= start)][::5]:
        x, y = F.loc[d], fwd[5].loc[d]
        m = x.notna() & y.notna()
        if m.sum() >= 80:
            top = x[m] >= x[m].quantile(0.9)
            xs.append(y[m][top].mean() - y[m].mean())
    xs = pd.Series(xs)
    print(f"{name:34} {out[0][0]:>+7.3f} {out[0][1]:>6.1f} {out[1][0]:>+7.3f} {out[1][1]:>6.1f} "
          f"{xs.mean() * 100:>+13.2f}% {(xs > 0).mean():>5.0%}")
