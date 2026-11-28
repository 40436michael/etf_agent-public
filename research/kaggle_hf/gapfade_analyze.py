"""Does buying at the day's VWAP lose after a strong US night (gap up, then fade)? Taiwan 150-stock universe.
VWAP proxy = typical price (H+L+C)/3 from Yahoo daily bars (dividend-adjusted).
usage: python -I gapfade_analyze.py DATA_DIR UNIVERSE_CSV"""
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


def load(name, traded=True):
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    if traded:                  # indices report no volume on Yahoo; stocks with none did not trade
        df = df[df.v > 0]
    f = df.a / df.c
    for k in "ohlc":
        df[k] = df[k] * f
    return df


def us_overnight(df):
    """Map each TW date to the return of the latest US session strictly before it."""
    r = df.c.pct_change().dropna()
    return r


sox = us_overnight(load("_SOX.json", traded=False))
tsm = us_overnight(load("TSM.json"))
twii = load("_TWII.json", traded=False)


def prior_us(series, d):
    i = series.index.searchsorted(d) - 1          # latest US session strictly before the Taiwan date
    return series.iloc[i] if i >= 0 else np.nan


rows = []
for code, info in uni.items():
    name = f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json"
    try:
        df = load(name)
    except Exception:
        continue
    tp = (df.h + df.l + df.c) / 3
    out = pd.DataFrame({
        "gap": df.o / df.c.shift(1) - 1,
        "buy_vwap": df.c / tp - 1,                       # P&L of buying at VWAP, marked at the close
        "intraday": df.c / df.o - 1,
        "defer": tp.shift(-1) / tp - 1,                  # >0: buying tomorrow costs more than today
        "c2c": df.c / df.c.shift(1) - 1,
    })
    out["code"] = code
    out["core"] = info["ai_exposure"] in ("核心", "相關")
    rows.append(out.dropna(subset=["gap", "buy_vwap"]))
panel = pd.concat(rows)
panel.index.name = "date"
days = panel.groupby(level=0).agg(gap=("gap", "mean"), buy_vwap=("buy_vwap", "mean"), intraday=("intraday", "mean"),
                                  defer=("defer", "mean"), c2c=("c2c", "mean"), n=("code", "size"))
days = days[days.n >= 100]
days["sox"] = [prior_us(sox, d) for d in days.index]
days["tsm"] = [prior_us(tsm, d) for d in days.index]
days["twii_gap"] = (twii.o / twii.c.shift(1) - 1).reindex(days.index)
days = days.dropna(subset=["sox"])
print(f"days {len(days)} from {days.index.min()} to {days.index.max()}; stock-days {len(panel)}")


def table(by, edges, label):
    cut = pd.cut(days[by] * 100, edges)
    g = days.groupby(cut, observed=True)
    print(f"\n== buckets by {label} (%) — universe equal-weight daily means")
    print(f"{'bucket':>14} {'days':>5} {label:>7} {'gap':>7} {'buyVWAP':>8} {'t':>6} {'defer':>7} {'t':>6} {'c2c':>7}")
    for k, x in g:
        bv, df_ = x.buy_vwap, x.defer.dropna()
        tb = bv.mean() / (bv.std(ddof=1) / np.sqrt(len(bv))) if len(bv) > 2 else np.nan
        td = df_.mean() / (df_.std(ddof=1) / np.sqrt(len(df_))) if len(df_) > 2 else np.nan
        print(f"{str(k):>14} {len(x):>5} {x[by].mean() * 100:>+7.2f} {x.gap.mean() * 100:>+7.2f} "
              f"{bv.mean() * 100:>+8.3f} {tb:>6.1f} {df_.mean() * 100:>+7.3f} {td:>6.1f} {x.c2c.mean() * 100:>+7.2f}")


edges = [-99, -3, -1.5, -0.5, 0.5, 1.5, 3, 99]
table("sox", edges, "SOX")
table("tsm", edges, "TSM")
table("gap", [-99, -1.5, -0.75, -0.25, 0.25, 0.75, 1.5, 99], "gap")
print("\nunconditional: buy_vwap {:+.3f}%  defer {:+.3f}%  gap {:+.3f}%".format(
    days.buy_vwap.mean() * 100, days.defer.mean() * 100, days.gap.mean() * 100))
for col in ("sox", "gap"):
    x, y = days[col].values, days.buy_vwap.values
    b = np.polyfit(x, y, 1)[0]
    resid = y - np.polyval(np.polyfit(x, y, 1), x)
    se = np.sqrt(resid.var(ddof=2) / ((x - x.mean()) ** 2).sum())
    print(f"slope buy_vwap ~ {col}: {b:+.3f} (t {b / se:+.1f}); corr {np.corrcoef(x, y)[0, 1]:+.2f}")

print("\n== stability: SOX > +1.5% nights, by year")
for yr, x in days.groupby(pd.Index([d.year for d in days.index])):
    s = x[x.sox > 0.015]
    t = x[x.sox < -0.015]
    print(f"{yr}: up-nights {len(s):>3} buyVWAP {s.buy_vwap.mean() * 100:+.3f}% defer {s.defer.mean() * 100:+.3f}% | "
          f"down-nights {len(t):>3} buyVWAP {t.buy_vwap.mean() * 100:+.3f}% defer {t.defer.mean() * 100:+.3f}% | "
          f"all {len(x)} buyVWAP {x.buy_vwap.mean() * 100:+.3f}%")

core = panel[panel.core].groupby(level=0).buy_vwap.mean().reindex(days.index)
rest = panel[~panel.core].groupby(level=0).buy_vwap.mean().reindex(days.index)
up = days.sox > 0.015
print(f"\nSOX>+1.5% nights: AI core/related buyVWAP {core[up].mean() * 100:+.3f}% vs others {rest[up].mean() * 100:+.3f}%")
print("today-like check (10/27):", days.tail(1)[["sox", "gap", "buy_vwap"]].to_string())
