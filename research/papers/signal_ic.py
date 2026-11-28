"""Read-only: rank IC of price/volume signals from the 2026-10-28 literature review, in the 150-stock universe,
3 years of Yahoo daily bars. Entry at the next day's VWAP proxy (typical price), as fills happen at the day's average
price; hold 5 or 20 days. The current momentum factor (60 days skipping 5, volatility-scaled, blended 0.5 with the
20-day return) is the baseline each new signal must add to.
usage: python -I signal_ic.py DATA_DIR UNIVERSE_CSV"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")       # -I ignores PYTHONIOENCODING; group names are Chinese
TPE = timezone(timedelta(hours=8))
data = Path(sys.argv[1])
uni = {r["code"]: r for r in csv.DictReader(open(sys.argv[2], encoding="utf-8-sig"))}


def bars(name: str) -> pd.DataFrame:
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"o": q["open"], "h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df[df.v > 0] if name[0].isdigit() else df


cols = {k: {} for k in ("c", "tp", "o", "v")}
for code, info in uni.items():
    df = bars(f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json")
    f = df.a / df.c                                   # adjustment factor, applied to every price
    cols["c"][code], cols["o"][code] = df.a, df.o * f
    cols["tp"][code] = (df.h + df.l + df.c) / 3 * f
    cols["v"][code] = df.v
C = pd.DataFrame(cols["c"]).sort_index()
TP, O, V = (pd.DataFrame(cols[k]).reindex(C.index) for k in ("tp", "o", "v"))
mkt = bars("_TWII.json").c.reindex(C.index).ffill()
C, TP, O, V, mkt = C.iloc[:-1], TP.iloc[:-1], O.iloc[:-1], V.iloc[:-1], mkt.iloc[:-1]     # drop a partial last bar
R = C.pct_change(fill_method=None)
M = mkt.pct_change()


def z(F: pd.DataFrame) -> pd.DataFrame:
    return F.sub(F.mean(axis=1), axis=0).div(F.std(axis=1), axis=0).clip(-3, 3)


# the current factor (strategy.yaml momentum: skip 5, lookback 60, blend_20d 0.5)
mom60 = (C.shift(5) / C.shift(65) - 1) / R.shift(5).rolling(60).std()
mom20 = C / C.shift(20) - 1
current = 0.5 * z(mom60) + 0.5 * z(mom20)

# frog in the pan (Da, Gurun & Warachka 2014; Goyal, Jegadeesh & Subrahmanyam 2025): information discreteness
def discreteness(n: int, skip: int = 0) -> pd.DataFrame:
    r = R.shift(skip)
    pos, neg = (r > 0).rolling(n).mean(), (r < 0).rolling(n).mean()
    past = C.shift(skip) / C.shift(skip + n) - 1
    return np.sign(past) * (neg - pos)               # low = many small moves in the direction of the past return
ID20, ID60 = discreteness(20), discreteness(60, 5)

# residual momentum (Blitz, Huij & Martens 2011): returns net of the market, beta from the past 120 days
beta = R.rolling(120).cov(M).div(M.rolling(120).var(), axis=0)
E = R - beta.shift(1).mul(M, axis=0)                 # residual daily returns, beta known the day before
resid20 = E.rolling(20).sum() / E.rolling(60).std()
resid60 = E.shift(5).rolling(60).sum() / E.shift(5).rolling(60).std()

# lottery (Bali, Cakici & Whitelaw 2011): the largest daily return of the past month
MAX20 = R.rolling(20).max()
# high-volume return premium (Gervais, Kaniel & Mingelgrin 2001): the last 5 days' volume against the 60 before
abvol = np.log(V.rolling(5).mean() / V.shift(5).rolling(60).mean())
# short-term reversal within the theme group (Da, Liu & Schaumburg 2014 use industry-adjusted returns)
ret5 = C / C.shift(5) - 1
group = pd.Series({c: uni[c]["theme_group"] for c in C.columns})
ind_ret5 = ret5 - ret5.T.groupby(group).transform("mean").T
# overnight against intraday returns (Lou, Polk & Skouras 2019)
night = np.log(O / C.shift(1))
day_ = np.log(C / O)
night20, day20 = night.rolling(20).sum(), day_.rolling(20).sum()

signals = {
    "current momentum (baseline)": current,
    "mom20": mom20,
    "-ID20 (continuous 20d)": -ID20,
    "-ID60 (continuous 60d, skip 5)": -ID60,
    "FIP: z(mom20) - z(ID20)": z(mom20) - z(ID20),
    "resid20 (vs TAIEX)": resid20,
    "resid60 (skip 5)": resid60,
    "MAX20 (lottery if IC<0)": MAX20,
    "abvol 5d/60d (HVRP if IC>0)": abvol,
    "ind_ret5 (reversal if IC<0)": ind_ret5,
    "night20": night20,
    "day20": day20,
}
fwd = {h: TP.shift(-(h + 1)) / TP.shift(-1) - 1 for h in (5, 20)}
start = C.index[260]
dates = C.index[C.index >= start]
half = dates[len(dates) // 2]


def ic_series(F: pd.DataFrame, Y: pd.DataFrame) -> pd.Series:
    out = {}
    for d in dates:
        x, y = F.loc[d], Y.loc[d]
        m = x.notna() & y.notna()
        if m.sum() >= 80:
            out[d] = x[m].rank().corr(y[m].rank())
    return pd.Series(out)


def tstat(s: pd.Series, step: int) -> float:
    s = s.iloc[::step]
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))


print(f"dates {start.date()} .. {C.index[-1].date()} ({len(dates)} days), stocks {C.shape[1]}; "
      f"halves split at {half.date()}")
print(f"{'signal':32} {'IC5':>7} {'t':>5} {'IC20':>7} {'t':>5} {'IC20 1st':>9} {'2nd':>7} {'top-dec 20d xs':>15} "
      f"{'corr w/ baseline':>17}")
for name, F in signals.items():
    i5, i20 = ic_series(F, fwd[5]), ic_series(F, fwd[20])
    xs = []
    for d in dates[::20]:
        x, y = F.loc[d], fwd[20].loc[d]
        m = x.notna() & y.notna()
        if m.sum() >= 80:
            xs.append(y[m][x[m] >= x[m].quantile(0.9)].mean() - y[m].mean())
    cb = pd.Series({d: F.loc[d].rank().corr(current.loc[d].rank()) for d in dates[::20]}).mean()
    print(f"{name:32} {i5.mean():>+7.3f} {tstat(i5, 5):>5.1f} {i20.mean():>+7.3f} {tstat(i20, 20):>5.1f} "
          f"{i20[i20.index < half].mean():>+9.3f} {i20[i20.index >= half].mean():>+7.3f} {np.mean(xs) * 100:>+14.2f}% "
          f"{cb:>+17.2f}")

print("\nadding a signal to the current factor (equal z weights), IC20:")
for name in ("-ID20 (continuous 20d)", "resid20 (vs TAIEX)", "MAX20 (lottery if IC<0)", "abvol 5d/60d (HVRP if IC>0)",
             "ind_ret5 (reversal if IC<0)", "night20", "day20"):
    sign = -1 if name.startswith(("MAX20", "ind_ret5")) else 1
    combo = current + sign * z(signals[name])
    s = ic_series(combo, fwd[20])
    print(f"  current {'-' if sign < 0 else '+'} {name:30} IC20 {s.mean():+.3f} (t {tstat(s, 20):.1f}); "
          f"1st {s[s.index < half].mean():+.3f}, 2nd {s[s.index >= half].mean():+.3f}")

# industry momentum (Moskowitz & Grinblatt 1999): the theme group's 20-day return, and the stock's own return against it
grp20 = mom20.T.groupby(group).transform("mean").T
own20 = mom20 - grp20
print("\ntheme-group momentum, IC20:")
for name, F in (("group mom20", grp20), ("own mom20 - group", own20), ("current + group mom20", current + z(grp20))):
    s = ic_series(F, fwd[20])
    print(f"  {name:30} IC20 {s.mean():+.3f} (t {tstat(s, 20):.1f}); 1st {s[s.index < half].mean():+.3f}, "
          f"2nd {s[s.index >= half].mean():+.3f}")

# the filter that bars a new buy after 2 or more limit-up days in 5 (daily return >= 9.5%)
up = (R >= 0.095).rolling(5).sum() >= 2
rows = []
for d in dates:
    y = fwd[20].loc[d]
    m = up.loc[d] & y.notna()
    if m.any():
        rows.append((d, y[m].mean() - y[y.notna()].mean(), int(m.sum())))
ev = pd.DataFrame(rows, columns=["d", "ex", "n"]).set_index("d")
weekly = ev.ex.iloc[::5]
print(f"\n2+ limit-up days in 5: {len(ev)} days with such stocks, {ev.n.sum()} stock-days; next 20 days vs the "
      f"universe {ev.ex.mean() * 100:+.2f}% (every 5th day: {weekly.mean() * 100:+.2f}%, t "
      f"{weekly.mean() / (weekly.std(ddof=1) / np.sqrt(len(weekly))):.1f}, n {len(weekly)})")

# robustness of the theme-group momentum: leave the stock out, other look-backs, AI groups only, a top-3 / bottom-3 group spread
print("\ntheme-group momentum, robustness (IC20, t, 1st half, 2nd half):")
cnt = mom20.notna().T.groupby(group).transform("sum").T
loo20 = (mom20.T.groupby(group).transform("sum").T - mom20) / (cnt - 1)
ai = group.index[group != "其他"]
for name, F, cols_ in (("leave-one-out group mom20", loo20, C.columns),
                       ("group mom10", (C / C.shift(10) - 1).T.groupby(group).transform("mean").T, C.columns),
                       ("group mom60 (skip 5)", (C.shift(5) / C.shift(65) - 1).T.groupby(group).transform("mean").T, C.columns),
                       ("group mom20, all but 其他", grp20, ai),
                       ("current, all but 其他", current, ai)):
    s = ic_series(F[cols_], fwd[20][cols_])
    print(f"  {name:30} {s.mean():+.3f} (t {tstat(s, 20):.1f}); {s[s.index < half].mean():+.3f}, {s[s.index >= half].mean():+.3f}")
gm = mom20.T.groupby(group).mean().T
gf = fwd[20].T.groupby(group).mean().T
spread = []
for d in dates[::20]:
    g = gm.loc[d].drop("其他", errors="ignore").dropna()
    if len(g) >= 6:
        top, bot = g.nlargest(3).index, g.nsmallest(3).index
        spread.append((d, gf.loc[d, top].mean() - gf.loc[d, bot].mean(), gf.loc[d, top].mean() - gf.loc[d, g.index].mean()))
sp = pd.DataFrame(spread, columns=["d", "top_bot", "top_avg"]).set_index("d")
print(f"  AI groups, top 3 by 20d return against bottom 3, next 20 days: {sp.top_bot.mean() * 100:+.2f}% "
      f"(t {sp.top_bot.mean() / (sp.top_bot.std(ddof=1) / np.sqrt(len(sp))):.1f}, n {len(sp)}, positive {(sp.top_bot > 0).mean():.0%}); "
      f"top 3 against all AI groups {sp.top_avg.mean() * 100:+.2f}%")
print("  groups:", "、".join(f"{g} {n}" for g, n in group.value_counts().items()))

# the same, leaving out groups of fewer than 5 stocks (a 1-stock group's "group momentum" is its own momentum)
big = [g for g, n in group.value_counts().items() if n >= 5 and g != "其他"]
cols5 = group.index[group.isin(big)]
s = ic_series(grp20[cols5], fwd[20][cols5])
print(f"\ngroups of 5+ stocks other than 其他, 金融 included ({len(big)} groups, {len(cols5)} stocks): group mom20 IC20 {s.mean():+.3f} "
      f"(t {tstat(s, 20):.1f}); {s[s.index < half].mean():+.3f}, {s[s.index >= half].mean():+.3f}")
spread = []
for d in dates[::20]:
    g = gm.loc[d, big].dropna()
    top, bot = g.nlargest(3).index, g.nsmallest(3).index
    spread.append((gf.loc[d, top].mean() - gf.loc[d, bot].mean(), gf.loc[d, top].mean() - gf.loc[d, g.index].mean()))
sp = pd.DataFrame(spread, columns=["top_bot", "top_avg"])
print(f"  top 3 against bottom 3, next 20 days: {sp.top_bot.mean() * 100:+.2f}% (t "
      f"{sp.top_bot.mean() / (sp.top_bot.std(ddof=1) / np.sqrt(len(sp))):.1f}, positive {(sp.top_bot > 0).mean():.0%}); "
      f"top 3 against the average {sp.top_avg.mean() * 100:+.2f}% (t "
      f"{sp.top_avg.mean() / (sp.top_avg.std(ddof=1) / np.sqrt(len(sp))):.1f})")

# strictly the AI theme groups: no 其他, 金融, 電信與公用, and no 1-stock group
ai8 = [g for g, n in group.value_counts().items() if n >= 5 and g not in ("其他", "金融", "電信與公用")]
cols8 = group.index[group.isin(ai8)]
s = ic_series(grp20[cols8], fwd[20][cols8])
c8 = ic_series(current[cols8], fwd[20][cols8])
print(f"\nAI theme groups only ({len(ai8)} groups, {len(cols8)} stocks): group mom20 IC20 {s.mean():+.3f} "
      f"(t {tstat(s, 20):.1f}); {s[s.index < half].mean():+.3f}, {s[s.index >= half].mean():+.3f}; "
      f"current factor {c8.mean():+.3f} (t {tstat(c8, 20):.1f})")
spread = []
for d in dates[::20]:
    g = gm.loc[d, ai8].dropna()
    top, bot = g.nlargest(3).index, g.nsmallest(3).index
    spread.append((gf.loc[d, top].mean() - gf.loc[d, bot].mean(), gf.loc[d, top].mean() - gf.loc[d, g.index].mean()))
sp = pd.DataFrame(spread, columns=["top_bot", "top_avg"])
print(f"  top 3 against bottom 3, next 20 days: {sp.top_bot.mean() * 100:+.2f}% (t "
      f"{sp.top_bot.mean() / (sp.top_bot.std(ddof=1) / np.sqrt(len(sp))):.1f}, positive {(sp.top_bot > 0).mean():.0%}); "
      f"top 3 against the average {sp.top_avg.mean() * 100:+.2f}% (t "
      f"{sp.top_avg.mean() / (sp.top_avg.std(ddof=1) / np.sqrt(len(sp))):.1f}, positive {(sp.top_avg > 0).mean():.0%})")
for wg in (0.25, 0.5, 0.75):
    blend = (1 - wg) * z(current) + wg * z(grp20)
    s = ic_series(blend[cols8], fwd[20][cols8])
    print(f"  AI groups, {1 - wg:.2f} current + {wg:.2f} group: IC20 {s.mean():+.3f} (t {tstat(s, 20):.1f}); "
          f"{s[s.index < half].mean():+.3f}, {s[s.index >= half].mean():+.3f}")
rows = []
for d in dates:
    y = fwd[20].loc[d, cols8]
    m = up.loc[d, cols8] & y.notna()
    if m.any():
        rows.append((d, y[m].mean() - y[y.notna()].mean(), int(m.sum())))
ev8 = pd.DataFrame(rows, columns=["d", "ex", "n"]).set_index("d")
wk = ev8.ex.iloc[::5]
print(f"\nAI groups, 2+ limit-up days in 5: {ev8.n.sum()} stock-days; next 20 days vs AI average {ev8.ex.mean() * 100:+.2f}% "
      f"(every 5th day {wk.mean() * 100:+.2f}%, t {wk.mean() / (wk.std(ddof=1) / np.sqrt(len(wk))):.1f}, n {len(wk)}, "
      f"positive {(wk > 0).mean():.0%}); 1st half {ev8.ex[ev8.index < half].mean() * 100:+.2f}%, "
      f"2nd {ev8.ex[ev8.index >= half].mean() * 100:+.2f}%")
# the 5-day steps above overlap (20-day holding); every 20th event day gives independent windows
for name, e in (("all 150", ev), ("AI groups", ev8)):
    nz = e.ex.iloc[::20]
    print(f"  {name}: every 20th event day {nz.mean() * 100:+.2f}% (t {nz.mean() / (nz.std(ddof=1) / np.sqrt(len(nz))):.1f}, "
          f"n {len(nz)}, positive {(nz > 0).mean():.0%})")

# how the group part should meet the program's 60-day-average filter (momentum is set to 0 below the average)
above = C > C.rolling(60).mean()
prog = z(current).where(above, 0.0)                                   # what the program uses today
zg = z(loo20)
variants = {"program today (zeroed below MA60)": prog,
            "0.5 program + 0.5 group (group not zeroed)": 0.5 * prog + 0.5 * zg,
            "0.5 / 0.5, then zeroed below MA60": (0.5 * z(current) + 0.5 * zg).where(above, 0.0)}
print("\nwith the 60-day-average filter, AI theme groups, IC20:")
for name, F in variants.items():
    s = ic_series(F[cols8], fwd[20][cols8])
    print(f"  {name:44} {s.mean():+.3f} (t {tstat(s, 20):.1f}); {s[s.index < half].mean():+.3f}, {s[s.index >= half].mean():+.3f}")
