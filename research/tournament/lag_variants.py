"""Read-only: when trailing the 6th place after day 4 of 24, which way of adding risk gives the best chance to finish
in the top 6 -- higher beta, fewer and bigger core names, a lower TSMC weight, or all of them?
Historical 24-day windows of the 150-stock universe (3 years of Yahoo adjusted closes), step 5 days. The field is 341
buy-and-hold teams: a third random picks, a third AI-tilted (2330 at 10-25%, 70% AI names), a third AI high-beta
(20-22 names from the high-beta half of AI names, 2330 at 10-25%). Our team starts day 4 trailing the field's 6th place
by g and holds a variant to day 24 (no stock-picking skill: names are drawn at random from the stated pool).
"Drift-neutral" removes each stock's 3-year mean daily return, so high-beta names don't win just because 2023-26 was
an AI bull market.
usage: python -I -X utf8 lag_variants.py DATA_DIR UNIVERSE_CSV"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TPE = timezone(timedelta(hours=8))
data = Path(sys.argv[1])
uni = {r["code"]: r for r in csv.DictReader(open(sys.argv[2], encoding="utf-8-sig"))}


def bars(name):
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df


C = pd.DataFrame({c: (lambda d: d[d.v > 0].a)(bars(f"{c}.TW.json" if i["market"] == "twse" else f"{c}.TWO.json"))
                  for c, i in uni.items()}).sort_index().iloc[:-1]
mkt = bars("_TWII.json").a.reindex(C.index).ffill()
codes = list(C.columns)
ai = np.array([uni[c]["ai_exposure"] in ("核心", "相關") for c in codes])
i2330 = codes.index("2330")
R = np.log(C).diff()
M = np.log(mkt).diff()
N_TEAMS, CUT, H, T0, STEP, LOOK, DRAWS = 341, 6, 24, 4, 5, 120, 400
GAPS = (0.0, 0.01, 0.025, 0.04, 0.06)
rng = np.random.default_rng(20261031)

VARIANTS = {   # name: (2330 weight, core count, core weight each, core pool, tail count, tail weight each)
    "normal (11 core, random AI)":           (0.21, 11, 0.055, "ai", 13, 0.011),
    "beta only (11 core, high-beta AI)":     (0.21, 11, 0.055, "hb", 13, 0.011),
    "concentration only (8 core x 7.5%)":    (0.21, 8, 0.075, "ai", 15, 0.011),
    "current lag (8 core, high-beta AI)":    (0.21, 8, 0.075, "hb", 15, 0.011),
    "conc + 2330 12% (9 core x 7.5%)":       (0.12, 9, 0.075, "ai", 16, 0.011),
    "max concentration (2330 10%, 9 x 9.5%)": (0.10, 9, 0.095, "ai", 10, 0.004),
    "lag v2 (2330 12%, 9 x 8.75%, tail 0.8%)": (0.12, 9, 0.0875, "ai", 10, 0.008),
    "lag v2, high-beta core":                 (0.12, 9, 0.0875, "hb", 10, 0.008),
}


def run(drift_neutral):
    LR = R - R.mean() if drift_neutral else R
    P = np.exp(LR.fillna(0).cumsum())
    out = []
    for s in range(LOOK + 1, len(C) - H - 1, STEP):
        win = C.iloc[s:s + H + 1]
        ok = win.notna().all().values & C.iloc[s - LOOK:s].notna().all().values
        G = (P.iloc[s:s + H + 1] / P.iloc[s]).values[:, ok]
        m = int(ok.sum())
        idx = np.flatnonzero(ok)
        p2330 = int(np.flatnonzero(idx == i2330)[0])
        hist = np.nan_to_num(R.iloc[s - LOOK:s].values[:, ok])
        mk = np.nan_to_num(M.iloc[s - LOOK:s].values)
        beta = np.array([np.cov(hist[:, k], mk)[0, 1] for k in range(m)]) / mk.var(ddof=1)
        ai_ok = ai[ok]
        pool_ai = np.array([k for k in np.flatnonzero(ai_ok) if k != p2330])
        pool_hb = pool_ai[beta[pool_ai] >= np.median(beta[pool_ai])]
        pool_all = np.array([k for k in range(m) if k != p2330])
        # field
        W, cash = np.zeros((N_TEAMS, m)), rng.uniform(0, 0.2, N_TEAMS)
        for j in range(N_TEAMS):
            kind = j % 3
            n = rng.integers(20, 23) if kind == 2 else rng.integers(20, 31)
            if kind == 0:
                W[j, rng.choice(m, n, replace=False)] = (1 - cash[j]) / n
                continue
            wt = rng.uniform(0.10, 0.25)
            pool = pool_hb if kind == 2 else pool_ai
            k_ai = min(len(pool), int(round((n - 1) * (1.0 if kind == 2 else 0.7))))
            pick = rng.choice(pool, k_ai, replace=False)
            rest = np.setdiff1d(pool_all, pick)
            pick = np.concatenate([pick, rng.choice(rest, n - 1 - k_ai, replace=False)])
            W[j, pick] = (1 - cash[j] - wt) / (n - 1)
            W[j, p2330] = wt
        V = G @ W.T + cash[None, :]
        r6 = -np.sort(-V, axis=1)[:, CUT - 1]
        G_rest = G[H] / G[T0]
        for name, (wt, nc, wc, cp, ntl, wtl) in VARIANTS.items():
            pool = pool_hb if cp == "hb" else pool_ai
            grow, beta_p = np.empty(DRAWS), np.empty(DRAWS)
            for d in range(DRAWS):
                core = rng.choice(pool, nc, replace=False)
                tail = rng.choice(np.setdiff1d(pool_all, core), ntl, replace=False)
                w = np.zeros(m)
                w[core], w[tail], w[p2330] = wc, wtl, wt
                c = 1 - w.sum()
                grow[d] = w @ G_rest + c
                beta_p[d] = w @ beta
            for g in GAPS:
                ours = r6[T0] * (1 - g) * grow
                out.append({"start": C.index[s], "variant": name, "gap": g, "top6": float((ours >= r6[H]).mean()),
                            "beta": float(beta_p.mean())})
    return pd.DataFrame(out)


for drift_neutral in (False, True):
    X = run(drift_neutral)
    recent = X.start >= X.start.max() - pd.Timedelta(days=365)
    print(f"\n== {'drift-neutral' if drift_neutral else 'raw returns'}: share finishing top 6 of {N_TEAMS}, "
          f"by gap to the 6th place at day {T0} (windows {X.start.nunique()}, {X.start.min().date()}..{X.start.max().date()})")
    for label, mask in (("all", X.start.notna()), ("last 12 months", recent)):
        tab = X[mask].pivot_table(index="variant", columns="gap", values="top6", aggfunc="mean")
        tab = tab.loc[list(VARIANTS)]
        b = X[mask].groupby("variant").beta.mean().loc[list(VARIANTS)]
        print(f"  [{label}]  " + "  ".join(f"gap {g:.1%}" for g in tab.columns) + "   beta")
        for v, row in tab.iterrows():
            print(f"  {v:40} " + "  ".join(f"{x:8.2%}" for x in row.values) + f"   {b[v]:.2f}")
