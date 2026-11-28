"""Read-only: in 24-trading-day windows of the 150-stock universe (3 years of Yahoo adjusted closes), how far the 6th of
354 buy-and-hold portfolios (20-30 names, 0-20% cash) gets ahead of the median, the daily tracking error between a
team and the 6th-place level, and how often a team that trails the 6th place at day 8 still finishes in the top 6.
Two fields: random picks, and AI-tilted picks (2330 at 10-25%, 70% of the rest from AI names).
usage: python -I -X utf8 rank_sim.py DATA_DIR UNIVERSE_CSV"""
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

closes = {}
for code, info in uni.items():
    name = f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json"
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    closes[code] = df[df.v > 0].a
C = pd.DataFrame(closes).sort_index().iloc[:-1]          # drop the fetch day's bar
codes = list(C.columns)
ai = np.array([uni[c]["ai_exposure"] in ("核心", "相關") for c in codes])
i2330 = codes.index("2330")
N_TEAMS, CUT, H, STEP = 354, 6, 24, 5
rng = np.random.default_rng(20261027)

rows, teams = [], []
for s in range(0, len(C) - H - 1, STEP):
    win = C.iloc[s:s + H + 1]
    ok = win.notna().all().values
    G = (win / win.iloc[0]).values[:, ok]
    m = int(ok.sum())
    ai_ok = ai[ok]
    p2330 = int(np.flatnonzero(np.flatnonzero(ok) == i2330)[0]) if ok[i2330] else None
    pool_ai = np.array([k for k in np.flatnonzero(ai_ok) if k != p2330])
    pool_ot = np.flatnonzero(~ai_ok)
    for model in ("random", "ai_tilt"):
        W, cash = np.zeros((N_TEAMS, m)), rng.uniform(0, 0.2, N_TEAMS)
        n_names = rng.integers(20, 31, N_TEAMS)
        for j, n in enumerate(n_names):
            if model == "random" or p2330 is None:
                W[j, rng.choice(m, n, replace=False)] = (1 - cash[j]) / n
            else:
                wt = rng.uniform(0.10, 0.25)
                k_ai = min(len(pool_ai), int(round((n - 1) * 0.7)))
                pick = np.concatenate([rng.choice(pool_ai, k_ai, replace=False),
                                       rng.choice(pool_ot, n - 1 - k_ai, replace=False)])
                W[j, pick] = (1 - cash[j] - wt) / (n - 1)
                W[j, p2330] = wt
        V = G @ W.T + cash[None, :]
        r6 = -np.sort(-V, axis=1)[:, CUT - 1]
        med = np.median(V, axis=1)
        dr, d6 = V[1:] / V[:-1] - 1, r6[1:] / r6[:-1] - 1
        te = (dr - d6[:, None]).std(axis=0, ddof=1)
        rec = {"start": C.index[s], "model": model, "te": float(np.median(te)),
               "mkt24": float(np.median(V[H]) - 1)}
        for t in (1, 4, 8, 16, 24):
            rec[f"gap{t}"] = float(r6[t] / med[t] - 1)
        rows.append(rec)
        g8 = r6[8] / V[8] - 1
        teams.append(pd.DataFrame({"model": model, "g8": g8, "top": V[H] >= r6[H], "n": n_names,
                                   "start": C.index[s]}))

R = pd.DataFrame(rows)
T = pd.concat(teams)
print(f"windows {R.start.nunique()} ({R.start.min().date()} .. {R.start.max().date()}), step {STEP} days, "
      f"{N_TEAMS} teams, cut = {CUT}th")
recent = R.start >= R.start.max() - pd.Timedelta(days=365)
for label, mask in (("all 3 years", R.start.notna()), ("last 12 months", recent)):
    print(f"\n== 6th place minus median ({label}); median [25%-75%] across windows")
    for model in ("random", "ai_tilt"):
        x = R[mask & (R.model == model)]
        cells = [f"day{t} {x[f'gap{t}'].median():+.1%} [{x[f'gap{t}'].quantile(.25):+.1%}..{x[f'gap{t}'].quantile(.75):+.1%}]"
                 for t in (1, 4, 8, 16, 24)]
        print(f"  {model:8} " + " | ".join(cells))
        print(f"  {'':8} daily TE team vs 6th-place level: median {x.te.median():.2%} "
              f"[{x.te.quantile(.25):.2%}..{x.te.quantile(.75):.2%}]; field median 24d return {x.mkt24.median():+.1%}")

print("\n== trailing the 6th place by g at day 8 (16 days left): share that finish in the top 6, buy-and-hold")
edges = [-1, 0, 0.01, 0.02, 0.04, 0.06, 0.08, 0.12, 9]
labels = ["already top6", "0-1%", "1-2%", "2-4%", "4-6%", "6-8%", "8-12%", ">12%"]
for model in ("random", "ai_tilt"):
    x = T[T.model == model]
    g = x.groupby(pd.cut(x.g8, edges, labels=labels), observed=True).top
    print(f"  {model:8} " + " | ".join(f"{k} {v.mean():.1%} (n {len(v)})" for k, v in g))
print("\n== share finishing top 6 by number of names (all windows)")
for model in ("random", "ai_tilt"):
    x = T[T.model == model]
    g = x.groupby(pd.cut(x.n, [19, 22, 25, 27, 30]), observed=True).top.mean()
    print(f"  {model:8} " + " | ".join(f"{k}: {v:.2%}" for k, v in g.items()) + f"  (base {CUT / N_TEAMS:.2%})")
