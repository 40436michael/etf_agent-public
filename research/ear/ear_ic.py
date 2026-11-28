"""Read-only research: does the stock's reaction around its earnings release (EAR) add to the EPS surprise (SUE) the
agent already uses in the season? The release day is proxied by the company's earnings call (MOPS calendar) inside
the filing window, since past filing dates are not on hand; only companies with such a call are scored.
- EAR: close(d0+1) / close(d0-2) - 1 minus TAIEX over the same days (d0 = the call day, or the next trade day)
- SUE: the agent's eps_sue (history 8, min 4) for that quarter
- target: typical price d0+22 / d0+2 - 1 minus TAIEX close over the same days (known after d0+1, traded on d0+2)
Each quarter's IC is the cross-sectional rank correlation; t across quarters.
usage: python -I ear_ic.py REPO DATA_DIR(yahoo) UNIVERSE EPS_CSV EPS_OLD_CSV CALLS_CSV"""
import csv
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
repo, ydir, unif, eps_new, eps_old, calls_csv = sys.argv[1:7]
sys.path.insert(0, repo)
from agent.ingest.earnings import eps_sue, single_quarter  # noqa: E402

TPE = timezone(timedelta(hours=8))
uni = {r["code"]: r for r in csv.DictReader(open(unif, encoding="utf-8-sig"))}


def bars(path: Path) -> pd.DataFrame:
    res = json.loads(path.read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=[datetime.fromtimestamp(t, TPE).date() for t in res["timestamp"]])
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df[df.v > 0]


C, TP = {}, {}
for code, info in uni.items():
    df = bars(Path(ydir) / (f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json"))
    C[code], TP[code] = df.a, (df.h + df.l + df.c) / 3 * df.a / df.c
C, TP = pd.DataFrame(C).sort_index(), pd.DataFrame(TP).sort_index()
mk = bars(Path(ydir) / "_TWII.json").c.reindex(C.index)
days = list(C.index)
pos = {d: i for i, d in enumerate(days)}

ytd: dict = {}
for p in (eps_old, eps_new):
    for r in csv.DictReader(open(p, encoding="utf-8")):
        y, s = r["season"].split("Q")
        ytd.setdefault((int(y), int(s)), {})[r["code"]] = float(r["eps"])
single = single_quarter(ytd)

calls = [(r["code"], date.fromisoformat(r["start"])) for r in csv.DictReader(open(calls_csv, encoding="utf-8"))]
DEADLINE = {1: (5, 15), 2: (8, 14), 3: (11, 14), 4: (3, 31)}
QEND = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}

rows = []
for y in range(2023, 2027):
    for s in (1, 2, 3, 4):
        if (y, s) > (2026, 2):
            continue
        qe = date(y, *QEND[s])
        dl = date(y + 1 if s == 4 else y, *DEADLINE[s])
        lo, hi = qe + timedelta(days=10), dl + timedelta(days=5)
        sue = eps_sue(single, (y, s), 8, 4)
        first = {}
        for code, d in sorted(calls, key=lambda x: x[1]):
            if code in uni and lo <= d <= hi and code not in first:
                first[code] = d
        for code, d in first.items():
            nxt = [x for x in days if x >= d]
            if not nxt or pos[nxt[0]] < 2 or pos[nxt[0]] + 22 >= len(days):
                continue
            i = pos[nxt[0]]
            c, t = C[code], TP[code]
            if any(np.isnan(v) for v in (c.iloc[i - 2], c.iloc[i + 1], t.iloc[i + 2], t.iloc[i + 22])):
                continue
            ear = c.iloc[i + 1] / c.iloc[i - 2] - 1 - (mk.iloc[i + 1] / mk.iloc[i - 2] - 1)
            fwd = t.iloc[i + 22] / t.iloc[i + 2] - 1 - (mk.iloc[i + 22] / mk.iloc[i + 2] - 1)
            pre = c.iloc[i - 2] / c.iloc[max(0, i - 22)] - 1 - (mk.iloc[i - 2] / mk.iloc[max(0, i - 22)] - 1)
            rows.append(dict(q=f"{y}Q{s}", code=code, d0=days[i], ear=ear, fwd=fwd, pre=pre, sue=sue.get(code),
                             ai=uni[code]["ai_exposure"] in ("核心", "相關")))
df = pd.DataFrame(rows)
print(f"events with a call in the filing window: {len(df)} over {df.q.nunique()} quarters "
      f"({df.q.min()}..{df.q.max()}); with a SUE: {df.sue.notna().sum()}; AI names {df.ai.sum()}")


def ic_table(d: pd.DataFrame, label: str):
    d = d.dropna(subset=["sue"]).copy()
    out = {}
    for q, g in d.groupby("q"):
        if len(g) < 12:
            continue
        r = g[["ear", "sue", "fwd", "pre"]].rank()
        both = (r.ear + r.sue)
        out[q] = dict(n=len(g), ear=r.ear.corr(r.fwd), sue=r.sue.corr(r.fwd), both=both.rank().corr(r.fwd),
                      ear_sue=r.ear.corr(r.sue), pre=r.pre.corr(r.fwd))
    t = pd.DataFrame(out).T
    print(f"\n{label}: {len(t)} quarters with 12+ names, {int(t.n.sum())} events, median {t.n.median():.0f} a quarter")
    for k, name in (("sue", "SUE (what the agent uses)"), ("ear", "EAR (3-day reaction)"),
                    ("both", "SUE + EAR (rank average)"), ("pre", "20 days before the release (context)")):
        s = t[k]
        print(f"  {name:38} IC {s.mean():+.3f} (t {s.mean() / s.std(ddof=1) * np.sqrt(len(s)):.1f}), "
              f"quarters > 0: {(s > 0).mean():.0%}")
    print(f"  rank corr of EAR with SUE: {t.ear_sue.mean():+.2f}")
    print("  by quarter (n, SUE, EAR, both): " + "; ".join(
        f"{q} {r.n:.0f} {r.sue:+.2f} {r.ear:+.2f} {r.both:+.2f}" for q, r in t.iterrows()))
    d["tert"] = d.groupby("q").ear.transform(lambda s: pd.qcut(s.rank(method="first"), 3, labels=False))
    sp = d.groupby("q").apply(lambda g: g[g.tert == 2].fwd.mean() - g[g.tert == 0].fwd.mean(), include_groups=False)
    print(f"  EAR top third minus bottom third, next 20 days vs TAIEX: {sp.mean():+.2%} "
          f"(t {sp.mean() / sp.std(ddof=1) * np.sqrt(len(sp)):.1f}, quarters > 0: {(sp > 0).mean():.0%})")


ic_table(df, "all 150")
ic_table(df[df.ai], "AI core + related (where the agent's z-scores live)")
recent = df[df.q >= "2025Q1"]
ic_table(recent, "all 150, 2025Q1 on")
