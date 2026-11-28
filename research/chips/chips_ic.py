"""Read-only: rank IC of margin (融資融券) and securities-lending short-sale (借券賣出) signals in the 150-stock universe,
3 years of daily data, same method as research/papers/signal_ic.py (entry at the next day's typical price as a VWAP
proxy, hold 5 or 20 days, t from non-overlapping samples, halves). The exchange posts these numbers around 21:00, after
the 19:30 run, so the default lag is one extra day (data of day d-1 for a decision made on day d).
Literature: individual margin buying lowers later returns in Taiwan (Academia Economic Papers 2018, 2006-2015 monthly);
shorting flows predict returns in Taiwan (Ko 2023, Pacific-Basin Finance Journal); short sellers are informed across
38 countries (Boehmer et al. 2022, RFS).
usage: python -I -X utf8 chips_ic.py PRICE_DIR UNIVERSE_CSV CHIPS_DIR [LAG]"""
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
LAG = int(sys.argv[4]) if len(sys.argv) > 4 else 1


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
    return d.set_index(pd.to_datetime(d.date)) if len(d) else None


cols = {k: {} for k in ("c", "tp", "v", "mb", "ml", "sb", "sbl", "sblb")}
for code, info in uni.items():
    m, s = finmind("TaiwanStockMarginPurchaseShortSale", code), finmind("TaiwanDailyShortSaleBalances", code)
    if m is None or s is None:
        continue
    df = bars(f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json")
    f = df.a / df.c
    cols["c"][code], cols["tp"][code], cols["v"][code] = df.a, (df.h + df.l + df.c) / 3 * f, df.v
    cols["mb"][code] = m.MarginPurchaseTodayBalance * 1000.0          # lots -> shares
    cols["ml"][code] = m.MarginPurchaseLimit * 1000.0                 # 25% of shares outstanding
    cols["sb"][code] = m.ShortSaleTodayBalance * 1000.0
    cols["sbl"][code] = s.SBLShortSalesShortSales * 1.0               # shares
    cols["sblb"][code] = s.SBLShortSalesCurrentDayBalance * 1.0
C = pd.DataFrame(cols["c"]).sort_index().iloc[:-1]
idx = C.index
TP, V, MB, ML, SB, SBL, SBLB = (pd.DataFrame(cols[k]).reindex(idx) for k in ("tp", "v", "mb", "ml", "sb", "sbl", "sblb"))
R = C.pct_change(fill_method=None)
shares = (ML * 4).ffill()
adv = V.rolling(20).mean()
group = pd.Series({c: uni[c]["theme_group"] for c in C.columns})


def z(F):
    return F.sub(F.mean(axis=1), axis=0).div(F.std(axis=1), axis=0).clip(-3, 3)


mom60 = (C.shift(5) / C.shift(65) - 1) / R.shift(5).rolling(60).std()
mom20 = C / C.shift(20) - 1
current = 0.5 * z(mom60) + 0.5 * z(mom20)
grp20 = mom20.T.groupby(group).transform("mean").T
current = 0.5 * current + 0.5 * z(grp20)                   # group_blend 0.5, as live

raw = {
    "margin chg 5d / ADV": (MB - MB.shift(5)) / adv,
    "margin chg 20d / ADV": (MB - MB.shift(20)) / adv,
    "margin chg 20d / shares": (MB - MB.shift(20)) / shares,
    "margin balance / shares": MB / shares,
    "short/margin ratio (券資比)": SB / MB.replace(0, np.nan),
    "SBL short sales 5d / ADV": SBL.rolling(5).sum() / adv,
    "SBL short sales 20d / ADV": SBL.rolling(20).sum() / adv,
    "SBL balance chg 20d / shares": (SBLB - SBLB.shift(20)) / shares,
    "SBL balance / shares": SBLB / shares,
}
signals = {k: v.shift(LAG) for k, v in raw.items()}
fwd = {h: TP.shift(-(h + 1)) / TP.shift(-1) - 1 for h in (5, 20)}
dates = idx[idx >= idx[130]]
half = dates[len(dates) // 2]
ai_cols = [c for c in C.columns if uni[c]["ai_exposure"] in ("核心", "相關")]
MIN = 0.6


def ic_series(F, Y):
    out = {}
    for d in dates:
        x, y = F.loc[d], Y.loc[d]
        m = x.notna() & y.notna()
        if m.sum() >= MIN * len(F.columns):
            out[d] = x[m].rank().corr(y[m].rank())
    return pd.Series(out, dtype=float)


def tstat(s, step):
    s = s.iloc[::step]
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))


print(f"stocks {C.shape[1]} (AI {len(ai_cols)}), dates {dates[0].date()} .. {dates[-1].date()} ({len(dates)}), "
      f"halves at {half.date()}, signal lag {LAG} day(s)")
for label, cs in (("all", list(C.columns)), ("AI only", ai_cols)):
    print(f"\n== {label}")
    print(f"{'signal':30} {'IC5':>7} {'t':>5} {'IC20':>7} {'t':>5} {'1st':>7} {'2nd':>7} {'top-dec 20d':>12} {'corr mom':>9}")
    for name, F in signals.items():
        F = F[cs]
        i5, i20 = ic_series(F, fwd[5][cs]), ic_series(F, fwd[20][cs])
        xs = []
        for d in dates[::20]:
            x, y = F.loc[d], fwd[20].loc[d, cs]
            m = x.notna() & y.notna()
            if m.sum() >= MIN * len(cs):
                xs.append(y[m][x[m] >= x[m].quantile(0.9)].mean() - y[m].mean())
        cb = pd.Series({d: F.loc[d].rank().corr(current.loc[d, cs].rank()) for d in dates[::20]}).mean()
        print(f"{name:30} {i5.mean():>+7.3f} {tstat(i5, 5):>5.1f} {i20.mean():>+7.3f} {tstat(i20, 20):>5.1f} "
              f"{i20[i20.index < half].mean():>+7.3f} {i20[i20.index >= half].mean():>+7.3f} {np.mean(xs) * 100:>+11.2f}% {cb:>+9.2f}")
    base = ic_series(current[cs], fwd[20][cs])
    print(f"  live momentum (with group blend) IC20 {base.mean():+.3f} (t {tstat(base, 20):.1f})")
    for name in ("margin chg 20d / ADV", "margin chg 20d / shares", "SBL short sales 20d / ADV", "SBL balance chg 20d / shares"):
        for sign in (-1, 1):
            s = ic_series(current[cs] + sign * 0.5 * z(signals[name][cs]), fwd[20][cs])
            print(f"  momentum {'-' if sign < 0 else '+'} 0.5 z({name:28}) IC20 {s.mean():+.3f} (t {tstat(s, 20):.1f}); "
                  f"1st {s[s.index < half].mean():+.3f}, 2nd {s[s.index >= half].mean():+.3f}")
