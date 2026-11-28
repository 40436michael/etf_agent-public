"""Read-only: does a neural network that reads each stock's last 60 daily returns and 20 days of volume predict the
cross-section of the next 20 days better than plain momentum? A numpy MLP (no PyTorch in the venv), trained on
2024-01..2025-10 and tested on 2025-11..2026-10, the same entry as signal_ic.py: next day's typical price, 20 days.
usage: python -I nn_ic.py DATA_DIR UNIVERSE_CSV"""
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


def bars(name: str) -> pd.DataFrame:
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
Y = TP.shift(-21) / TP.shift(-1) - 1                       # buy at tomorrow's VWAP proxy, hold 20 days
Zr = R.sub(R.mean(axis=1), axis=0).div(R.std(axis=1), axis=0).clip(-4, 4)        # each day's cross-section
lv = np.log(V / V.rolling(60).mean()).clip(-3, 3)
codes, dates = list(C.columns), C.index
cols = {c: i for i, c in enumerate(codes)}
group = pd.Series({c: uni[c]["theme_group"] for c in codes})


def rank01(s: pd.Series) -> pd.Series:
    return s.rank(pct=True) - 0.5


X, T, D, K = [], [], [], []
zr, lvv = Zr.to_numpy(), lv.to_numpy()
for t in range(80, len(dates)):
    y = Y.iloc[t]
    target = rank01(y)
    for c in codes:
        j = cols[c]
        seq_r, seq_v = zr[t - 59:t + 1, j], lvv[t - 19:t + 1, j]
        if np.isnan(seq_r).any() or np.isnan(seq_v).any():
            continue
        X.append(np.concatenate([seq_r, seq_v]))
        T.append(target[c] if not np.isnan(y[c]) else np.nan)
        D.append(dates[t])
        K.append(c)
X, T, D, K = np.array(X, dtype=np.float32), np.array(T, dtype=np.float32), np.array(D), np.array(K)
test_start = pd.Timestamp("2025-11-07")
train_end = test_start - pd.Timedelta(days=31)              # a gap longer than the 20-day target window
tr = (D < train_end) & ~np.isnan(T)
tr_dates = np.unique(D[tr])
val_from = tr_dates[int(len(tr_dates) * 0.8)]
fit, val = tr & (D < val_from), tr & (D >= val_from)
te = (D >= test_start) & ~np.isnan(T)
print(f"samples: fit {fit.sum():,} ({D[fit].min().date()}..{D[fit].max().date()}), val {val.sum():,}, "
      f"test {te.sum():,} ({D[te].min().date()}..{D[te].max().date()}), inputs {X.shape[1]}")


def daily_ic(pred, mask):
    out = {}
    for d in np.unique(D[mask]):
        m = mask & (D == d)
        if m.sum() >= 80:
            out[d] = pd.Series(pred[m]).rank().corr(pd.Series(T[m]).rank())
    return pd.Series(out).sort_index()


def tstat(s, step=20):
    s = s.iloc[::step]
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))


def train(seed, hidden=(32, 16), epochs=60, lr=1e-3, l2=1e-4, batch=512):
    rng = np.random.default_rng(seed)
    sizes = [X.shape[1], *hidden, 1]
    W = [rng.normal(0, np.sqrt(2 / a), (a, b)).astype(np.float32) for a, b in zip(sizes[:-1], sizes[1:])]
    B = [np.zeros(b, dtype=np.float32) for b in sizes[1:]]
    mW, vW, mB, vB = [np.zeros_like(w) for w in W], [np.zeros_like(w) for w in W], [np.zeros_like(b) for b in B], [np.zeros_like(b) for b in B]
    idx = np.where(fit)[0]
    best, best_ic, step, wait = None, -9, 0, 0

    def predict(x):
        h = x
        for i in range(len(W) - 1):
            h = np.maximum(h @ W[i] + B[i], 0)
        return (h @ W[-1] + B[-1]).ravel()

    for ep in range(epochs):
        rng.shuffle(idx)
        for s in range(0, len(idx), batch):
            b = idx[s:s + batch]
            hs = [X[b]]
            for i in range(len(W) - 1):
                hs.append(np.maximum(hs[-1] @ W[i] + B[i], 0))
            out = (hs[-1] @ W[-1] + B[-1]).ravel()
            g = (2 * (out - T[b]) / len(b))[:, None].astype(np.float32)
            for i in range(len(W) - 1, -1, -1):
                gW, gB = hs[i].T @ g + l2 * W[i], g.sum(0)
                if i:
                    g = (g @ W[i].T) * (hs[i] > 0)
                step_ = step + 1
                for p, gr, m, v in ((W, gW, mW, vW), (B, gB, mB, vB)):
                    m[i] = 0.9 * m[i] + 0.1 * gr
                    v[i] = 0.999 * v[i] + 0.001 * gr * gr
                    p[i] -= lr * (m[i] / (1 - 0.9 ** step_)) / (np.sqrt(v[i] / (1 - 0.999 ** step_)) + 1e-8)
            step += 1
        ic = daily_ic(predict(X), val).mean()
        if ic > best_ic:
            best_ic, best, wait = ic, ([w.copy() for w in W], [b.copy() for b in B]), 0
        else:
            wait += 1
            if wait >= 8:
                break
    W[:], B[:] = best
    return predict(X), best_ic, ep + 1


preds = []
for seed in range(5):
    p, vic, n = train(seed)
    s = daily_ic(p, te)
    preds.append(p)
    print(f"seed {seed}: stopped after {n} epochs, validation IC {vic:+.3f}; test IC20 {s.mean():+.3f} (t {tstat(s):.1f})")
ens = np.mean(preds, axis=0)
s = daily_ic(ens, te)
print(f"5-seed ensemble: test IC20 {s.mean():+.3f} (t {tstat(s):.1f}); fit-period IC {daily_ic(ens, fit).mean():+.3f}")

# the simple signals on the same test rows
def z(F):
    return F.sub(F.mean(axis=1), axis=0).div(F.std(axis=1), axis=0).clip(-3, 3)
mom20 = C / C.shift(20) - 1
mom60 = (C.shift(5) / C.shift(65) - 1) / R.shift(5).rolling(60).std()
current = 0.5 * z(mom60) + 0.5 * z(mom20)
cnt = mom20.notna().T.groupby(group).transform("sum").T
loo = (mom20.T.groupby(group).transform("sum").T - mom20) / (cnt - 1)
for name, F in (("mom20", mom20), ("current momentum", current), ("group momentum (leave-one-out)", loo),
                ("current + group (0.5/0.5)", 0.5 * z(current) + 0.5 * z(loo))):
    vals = np.array([F.at[d, k] if d in F.index else np.nan for d, k in zip(D, K)], dtype=np.float64)
    ok = te & ~np.isnan(vals)
    s = daily_ic(np.where(np.isnan(vals), 0, vals), ok)
    print(f"{name:32} test IC20 {s.mean():+.3f} (t {tstat(s):.1f})")
