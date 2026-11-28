"""Does KR/JP peer data add information for TW sub-theme returns beyond the US overnight session and TW's own move?
Usage: krjp_analyze.py SERIES_JSON OUT_TXT"""
import json
import sys
from bisect import bisect_left
from datetime import date

import numpy as np

data = json.load(open(sys.argv[1], encoding="utf-8"))
S, members = data["series"], data["members"]


def rets(sym, keep=None):
    s = S[sym]
    pts = [(date.fromisoformat(d), a) for d, a in zip(s["dates"], s["adj"]) if keep is None or d in keep]
    return {pts[i][0]: pts[i][1] / pts[i - 1][1] - 1 for i in range(1, len(pts)) if pts[i - 1][1]}


tw_days_iso = set(S["^TWII"]["dates"])
T = sorted(date.fromisoformat(d) for d in tw_days_iso)
R = {}


def r_of(sym):
    if sym not in R:
        R[sym] = rets(sym, tw_days_iso if sym.endswith((".TW", ".TWO")) or sym == "^TWII" else None)
    return R[sym]


def group_ret(syms):
    out = {}
    for t in T:
        v = [r_of(s)[t] for s in syms if t in r_of(s)]
        if v:
            out[t] = float(np.mean(v))
    return out


def last_before(sym, t):
    """Return of `sym` on its latest session strictly before calendar day t (what a decision for t can see)."""
    days = sorted(r_of(sym))
    i = bisect_left(days, t) - 1
    return (days[i], r_of(sym)[days[i]]) if i >= 0 else (None, None)


def cum_before(sym, t, n):
    days = sorted(r_of(sym))
    i = bisect_left(days, t)
    if i < n:
        return None
    return float(np.prod([1 + r_of(sym)[d] for d in days[i - n:i]]) - 1)


def ols(y, X):
    X = np.column_stack([np.ones(len(y))] + X)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    r2 = 1 - resid.var() / y.var()
    s2 = resid @ resid / (len(y) - X.shape[1])
    se = np.sqrt(np.diag(s2 * np.linalg.inv(X.T @ X)))
    return r2, beta, beta / se


def corr(a, b):
    return float(np.corrcoef(a, b)[0, 1])


def tw(code_list):
    return [s for s in members if s.split(".")[0] in code_list]


by_group = {}
for s, (g, _, _) in members.items():
    by_group.setdefault(g, []).append(s)
PAIRS = [
    ("大盤 ^TWII", ["^TWII"], "^SOX", ["^KS11", "^N225"]),
    ("台積電 2330", tw(["2330"]), "TSM", ["^KS11", "^N225", "8035.T"]),
    ("記憶體 7 檔", by_group["記憶體"], "MU", ["000660.KS", "005930.KS", "285A.T"]),
    ("測試介面與設備 14 檔", by_group["測試介面與設備"], "^SOX", ["6857.T", "8035.T", "6146.T", "042700.KS", "058470.KQ"]),
    ("PCB/CCL/載板 13 檔", by_group["PCB/CCL/載板"], "NVDA", ["4062.T", "009150.KS", "3110.T", "007660.KS", "5706.T"]),
    ("網通與光通訊 10 檔", by_group["網通與光通訊"], "ANET", ["5803.T", "5801.T", "5802.T"]),
    ("散熱與電源 9 檔", by_group["散熱與電源"], "VRT", ["267260.KS", "010120.KS", "298040.KS", "6501.T"]),
    ("被動元件 2327", tw(["2327"]), "^SOX", ["6981.T", "009150.KS"]),
    ("矽晶圓 3 檔", tw(["6488", "5483", "6182"]), "^SOX", ["4063.T", "3436.T"]),
    ("ASIC 3443/3661", tw(["3443", "3661"]), "AVGO", ["6526.T"]),
]

L = [f"TW days {T[0]}..{T[-1]} ({len(T)}); returns from Yahoo adjusted closes; TW stocks aligned to ^TWII days.",
     "Daily: target = TW group return on day t+1. Base model = US peer's last session before t+1 + TW group on day t.",
     "  same = corr(TW group day t, KR/JP peer same calendar day) | lead = corr(TW t+1, peer's last session before t+1)",
     "  dR2 = R2 gain from adding the KR/JP peer to the base model | t = its t-stat (plain OLS)",
     "Weekly: non-overlapping 5-day blocks; target = next 5 TW days; predictors = trailing 5 sessions of each series.", ""]
for label, syms, us, peers in PAIRS:
    G = group_ret(syms)
    L.append(f"## {label} | US peer {us}")
    rows_y, rows_us, rows_tw = [], [], []
    base_idx = []
    for i in range(len(T) - 1):
        t, nxt = T[i], T[i + 1]
        _, u = last_before(us, nxt)
        if t in G and nxt in G and u is not None:
            base_idx.append(i)
    y = np.array([G[T[i + 1]] for i in base_idx])
    xu = np.array([last_before(us, T[i + 1])[1] for i in base_idx])
    xt = np.array([G[T[i]] for i in base_idx])
    r2b, _, tb = ols(y, [xu, xt])
    L.append(f"  daily base: n={len(y)} R2={r2b:.3f} | corr(US→TW t+1)={corr(y, xu):+.2f} t={tb[1]:+.1f} | "
             f"corr(TW t→t+1)={corr(y, xt):+.2f}")
    # weekly blocks
    starts = list(range(5, len(T) - 5, 5))
    wy = np.array([np.prod([1 + G.get(T[j], 0.0) for j in range(s + 1, s + 6)]) - 1 for s in starts])
    wt = np.array([np.prod([1 + G.get(T[j], 0.0) for j in range(s - 4, s + 1)]) - 1 for s in starts])
    wu = np.array([cum_before(us, T[s + 1], 5) or 0.0 for s in starts])
    r2wb, _, twb = ols(wy, [wu, wt])
    L.append(f"  weekly base: n={len(wy)} R2={r2wb:.3f} | t(US 5d)={twb[1]:+.1f} t(TW 5d)={twb[2]:+.1f}")
    for p in peers:
        same_pairs = [(G[t], r_of(p)[t]) for t in T if t in G and t in r_of(p)]
        same = corr(*map(np.array, zip(*same_pairs)))
        xa = np.array([last_before(p, T[i + 1])[1] for i in base_idx], dtype=float)
        ok = ~np.isnan(xa)
        lead = corr(y[ok], xa[ok])
        r2b_ok, _, _ = ols(y[ok], [xu[ok], xt[ok]])
        r2a, _, ta = ols(y[ok], [xu[ok], xt[ok], xa[ok]])
        wa = np.array([cum_before(p, T[s + 1], 5) for s in starts], dtype=float)
        okw = ~np.isnan(wa)
        r2wb_ok, _, _ = ols(wy[okw], [wu[okw], wt[okw]])
        r2wa, _, twa = ols(wy[okw], [wu[okw], wt[okw], wa[okw]])
        L.append(f"  {p:<10} same={same:+.2f} lead={lead:+.2f} | daily dR2={r2a - r2b_ok:+.3f} t={ta[3]:+.1f} "
                 f"| weekly dR2={r2wa - r2wb_ok:+.3f} t={twa[3]:+.1f} (n={okw.sum()})")
    L.append("")

# tail days: the worst TAIEX days, with what KR/JP did the same day and what the US did the night before
tw_r = r_of("^TWII")
L.append("## Worst 8 TAIEX days: same-day KOSPI / Nikkei, prior US session SOX, USD/JPY 5-session change before")
for t in sorted(tw_r, key=tw_r.get)[:8]:
    ks, nk = r_of("^KS11").get(t), r_of("^N225").get(t)
    d_us, sx = last_before("^SOX", t)
    jp5 = cum_before("JPY=X", t, 5)
    L.append(f"  {t} TAIEX {tw_r[t]:+.2%} | KOSPI {ks:+.2%} | Nikkei {nk:+.2%} | SOX({d_us}) {sx:+.2%} | "
             f"USDJPY 5d {jp5:+.2%}" if ks is not None and nk is not None else f"  {t} TAIEX {tw_r[t]:+.2%} (KR/JP closed)")

# TW-closed days on which KR/JP traded: their move is new information for TW's next session
L.append("")
L.append("## Weekdays TW was closed but KOSPI or Nikkei traded (KR/JP moves TW had not priced yet)")
asia_days = sorted(set(r_of("^KS11")) | set(r_of("^N225")))
tw_set = set(T)
for d in asia_days:
    if d not in tw_set and d.weekday() < 5 and d > T[0]:
        nxt = T[bisect_left(T, d)] if bisect_left(T, d) < len(T) else None
        L.append(f"  {d} KOSPI {r_of('^KS11').get(d, float('nan')):+.2%} Nikkei {r_of('^N225').get(d, float('nan')):+.2%}"
                 f" -> TW next {nxt}: {tw_r.get(nxt, float('nan')):+.2%}")

open(sys.argv[2], "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
print("done", len(L))
