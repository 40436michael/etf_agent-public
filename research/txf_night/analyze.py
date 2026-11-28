"""How the TX night session's change (15:00–05:00, booked under the next trading day) relates to that day's TAIEX:
the open, the day's average price (typical price as a proxy for VWAP, the contest's fill price) and the close.
usage: python -I analyze.py RAW_DIR"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
raw = Path(sys.argv[1])
rows = []
for f in sorted(raw.glob("tx_*.csv")):
    for r in csv.DictReader(f.read_text(encoding="utf-8").splitlines()):
        month = (r["到期月份(週別)"] or "").strip()
        if r["契約"] != "TX" or not month.isdigit() or len(month) != 6:
            continue                                   # weeklies and spreads out
        try:
            rows.append({"date": pd.Timestamp(r["交易日期"]), "month": month, "session": r["交易時段"].strip(),
                         "open": float(r["開盤價"]), "close": float(r["收盤價"]), "vol": float(r["成交量"]),
                         "chg_pct": float(r["漲跌%"].strip().rstrip("%")) / 100,
                         "settle": float(r["結算價"]) if r["結算價"].strip() not in ("-", "") else np.nan})
        except ValueError:
            continue
df = pd.DataFrame(rows)
top = df.sort_values("vol").groupby(["date", "session"]).tail(1)            # the most traded month per session
night = top[top.session == "盤後"].set_index("date")
day = df[df.session == "一般"].set_index(["date", "month"])

tw = json.loads((raw / "twii.json").read_text(encoding="utf-8"))["chart"]["result"][0]
q = tw["indicators"]["quote"][0]
TPE = timezone(timedelta(hours=8))
ix = pd.DataFrame({"o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"]},
                  index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in tw["timestamp"]])).dropna()
ix = ix[~ix.index.duplicated(keep="last")]
ix["prev"] = ix.c.shift(1)
ix["open_gap"] = ix.o / ix.prev - 1
ix["avg_gap"] = (ix.h + ix.l + ix.c) / 3 / ix.prev - 1            # the day's average price against the last close
ix["close_ret"] = ix.c / ix.prev - 1
ix["intraday"] = ix.c / ix.o - 1

d = ix.join(night[["chg_pct", "month", "close"]].rename(columns={"close": "night_close"}), how="inner").dropna()
# the futures day session of the same month: its 08:45 open against the night close
fo = [day.loc[(t, m), "open"] if (t, m) in day.index else np.nan for t, m in zip(d.index, d.month)]
d["fut_open_vs_night"] = np.array(fo, dtype=float) / d.night_close - 1
d = d[d.index >= d.index.min()]
x = d.chg_pct
print(f"days {len(d)} ({d.index.min().date()} .. {d.index.max().date()}); night change sd {x.std():.2%}, "
      f"|change| ≥ 1.5% on {(x.abs() >= 0.015).sum()} days")


def fit(y):
    m = x.notna() & y.notna()
    b = np.polyfit(x[m], y[m], 1)
    r = np.corrcoef(x[m], y[m])[0, 1]
    hit = (np.sign(x[m]) == np.sign(y[m]))[x[m].abs() > 0.002].mean()
    return b[0], b[1], r, r * r, hit


print("\nTAIEX against the night change (slope: how much of the night's move shows up; hit: same sign when |night| > 0.2%)")
print(f"{'target':34} {'slope':>6} {'icpt':>8} {'corr':>6} {'R2':>5} {'hit':>5}")
for name, col in (("open vs last close", "open_gap"), ("day's average vs last close", "avg_gap"),
                  ("close vs last close", "close_ret"), ("close vs open (the day itself)", "intraday"),
                  ("futures 08:45 open vs night close", "fut_open_vs_night")):
    s, i, r, r2, h = fit(d[col])
    print(f"{name:34} {s:>6.2f} {i:>+8.4%} {r:>6.2f} {r2:>5.2f} {h:>5.0%}")

bins = [-1, -0.03, -0.015, -0.005, 0.005, 0.015, 0.03, 1]
labels = ["≤−3%", "−3%~−1.5%", "−1.5%~−0.5%", "±0.5%", "0.5%~1.5%", "1.5%~3%", "≥3%"]
d["bucket"] = pd.cut(x, bins, labels=labels)
g = d.groupby("bucket", observed=True)
tab = pd.DataFrame({"days": g.size(), "night": g.chg_pct.mean(), "open": g.open_gap.mean(), "average": g.avg_gap.mean(),
                    "close": g.close_ret.mean(), "intraday": g.intraday.mean(),
                    "close same sign": g.apply(lambda t: (np.sign(t.close_ret) == np.sign(t.chg_pct)).mean())})
print("\nby the night's change (means):")
print(tab.to_string(float_format=lambda v: f"{v:+.2%}"))

print("\nthe last 12 months only:")
last = d[d.index >= d.index.max() - pd.Timedelta(days=365)]
x_all = x
for name, col in (("open vs last close", "open_gap"), ("day's average vs last close", "avg_gap"),
                  ("close vs last close", "close_ret"), ("close vs open", "intraday")):
    m = last[col].notna()
    b = np.polyfit(last.chg_pct[m], last[col][m], 1)
    r = np.corrcoef(last.chg_pct[m], last[col][m])[0, 1]
    print(f"  {name:32} slope {b[0]:.2f} corr {r:.2f} (days {m.sum()})")

big = d[x.abs() >= 0.015]
print(f"\nnights with |change| ≥ 1.5% ({len(big)} days, the morning trigger): the day kept the night's direction at the "
      f"close on {(np.sign(big.close_ret) == np.sign(big.chg_pct)).mean():.0%}; open→close moved against the night on "
      f"{(np.sign(big.intraday) == -np.sign(big.chg_pct)).mean():.0%}; mean close/night ratio "
      f"{(big.close_ret / big.chg_pct).median():.2f} (median)")
print("\nrecent days:")
print(d[["chg_pct", "open_gap", "avg_gap", "close_ret", "intraday"]].tail(8).to_string(float_format=lambda v: f"{v:+.2%}"))
