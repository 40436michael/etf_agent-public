"""Read-only research: does Bitcoin's weekend move (the one liquid risk asset trading while Taiwan and the US are
shut) tell the Sunday 19:30 or Monday 05:30 run anything about Monday's Taiwan market beyond Friday's US close?
- BTC Sunday: close of the hourly bar after the US Friday close (21:00 UTC) to Sunday 11:00 UTC (19:00 TPE)
- BTC Monday: to Sunday 21:00 UTC (05:00 TPE Monday, before CME futures reopen)
- TAIEX: Monday open gap (priced before we can trade) and Monday typical price (H+L+C)/3, a VWAP proxy, to the
  Monday and Tuesday close (what a Monday trade at VWAP would earn)
- control: TSM ADR and SOX on the Friday US session; residuals from an OLS on both
usage: python -I btc_weekend.py RAW_DIR"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
raw = Path(sys.argv[1])
TPE = timezone(timedelta(hours=8))


def chart(name, tz):
    res = json.loads((raw / f"{name}.json").read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    idx = [datetime.fromtimestamp(t, tz) for t in res["timestamp"]]
    df = pd.DataFrame({"o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"]}, index=idx).dropna()
    return df[~df.index.duplicated(keep="last")]


btc = chart("btc_1h", timezone.utc)
btc.index = btc.index + timedelta(hours=1)         # a bar's close is the price at its end
tw = chart("twii", TPE)
tw.index = [d.date() for d in tw.index]
ET = timezone(timedelta(hours=-5))
us = {}
for n in ("tsm", "sox"):
    d = chart(n, timezone(timedelta(hours=-4)))
    d.index = [x.date() for x in d.index]
    us[n] = d.c.pct_change()


def btc_at(ts):
    s = btc.c[btc.index <= ts]
    return s.iloc[-1] if len(s) and (ts - s.index[-1]) <= timedelta(hours=2) else np.nan


days = list(tw.index)
rows = []
for i in range(1, len(days) - 1):
    m, f = days[i], days[i - 1]
    if m.weekday() != 0 or (m - f).days != 3 or f not in us["tsm"].index or f not in us["sox"].index:
        continue
    fri = datetime(f.year, f.month, f.day, 21, tzinfo=timezone.utc)
    sun11 = fri + timedelta(days=1, hours=14)
    sun21 = fri + timedelta(days=2)
    b0 = btc_at(fri)
    if np.isnan(b0):
        continue
    t = tw.loc[m]
    tp = (t.h + t.l + t.c) / 3
    rows.append(dict(m=m, btc_sun=btc_at(sun11) / b0 - 1, btc_mon=btc_at(sun21) / b0 - 1,
                     tsm=us["tsm"][f], sox=us["sox"][f], gap=t.o / tw.c[f] - 1,
                     vwap_close=t.c / tp - 1, vwap_tue=tw.c[days[i + 1]] / tp - 1))
df = pd.DataFrame(rows).dropna()
print(f"Mondays after a plain Fri-Mon weekend with BTC hourly data: {len(df)} ({df.m.min()}..{df.m.max()})")
print(f"BTC weekend move, Fri 21:00 UTC to Sun 21:00 UTC: median |move| {df.btc_mon.abs().median():.2%}, "
      f"beyond ±3%: {(df.btc_mon.abs() > 0.03).mean():.0%} of weekends")
X = np.column_stack([np.ones(len(df)), df.tsm, df.sox])


def resid(y):
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return y - X @ beta, 1 - ((y - X @ beta) ** 2).sum() / ((y - y.mean()) ** 2).sum()


def corr_t(a, b):
    r = np.corrcoef(a, b)[0, 1]
    return r, r * np.sqrt((len(a) - 2) / (1 - r * r))


for y_name, label in (("gap", "Monday open gap (priced before any trade)"),
                      ("vwap_close", "Monday VWAP proxy -> Monday close (tradable)"),
                      ("vwap_tue", "Monday VWAP proxy -> Tuesday close (tradable)")):
    y = df[y_name].to_numpy()
    e, r2 = resid(y)
    print(f"\n{label}: Friday TSM ADR + SOX explain R² {r2:.2f}")
    for b_name, b_label in (("btc_sun", "BTC to Sunday 19:00 TPE"), ("btc_mon", "BTC to Monday 05:00 TPE")):
        r, t = corr_t(df[b_name], y)
        rr, tt = corr_t(df[b_name], e)
        print(f"  {b_label}: corr {r:+.2f} (t {t:.1f}); with Friday's US moves taken out {rr:+.2f} (t {tt:.1f})")
    for lo, hi, nm in ((-1, -0.03, "BTC weekend <= -3%"), (-0.03, 0.03, "BTC within ±3%"), (0.03, 1, "BTC weekend >= +3%")):
        s = (df.btc_mon > lo) & (df.btc_mon <= hi)
        print(f"  {nm:20} n={s.sum():3}  mean {df[y_name][s].mean():+.2%}  residual {e[s.to_numpy()].mean():+.2%}")
