"""After a big TX night move, do the next days continue or reverse it? TAIEX 2021-10..2026-10, and an equal-weight
basket of our AI theme groups over the 3 years of stock bars. Returns are measured from the event day's close (the
drift after the day the night fed into) and from its average price (typical price, the fill a morning reaction
would get), each against the same horizon over all days.
usage: python -I after.py RAW_DIR STOCK_DATA_DIR UNIVERSE_CSV"""
import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
raw, sdir = Path(sys.argv[1]), Path(sys.argv[2])
uni = {r["code"]: r for r in csv.DictReader(open(sys.argv[3], encoding="utf-8-sig"))}
TPE = timezone(timedelta(hours=8))
rows = []
for f in sorted(raw.glob("tx_*.csv")):
    for r in csv.DictReader(f.read_text(encoding="utf-8").splitlines()):
        month = (r["到期月份(週別)"] or "").strip()
        if r["契約"] != "TX" or not month.isdigit() or len(month) != 6 or r["交易時段"].strip() != "盤後":
            continue
        try:
            rows.append({"date": pd.Timestamp(r["交易日期"]), "vol": float(r["成交量"]),
                         "x": float(r["漲跌%"].strip().rstrip("%")) / 100})
        except ValueError:
            continue
night = pd.DataFrame(rows).sort_values("vol").groupby("date").tail(1).set_index("date").x.sort_index()


def bars(path: Path, adjusted: bool):
    res = json.loads(path.read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"]},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    if adjusted:
        adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose")
        if adj:
            f = pd.Series(adj, index=df.index) / df.c
            df = df.mul(f, axis=0)
    df = df[~df.index.duplicated(keep="last")].dropna()
    return df.c, (df.h + df.l + df.c) / 3


idx_c, idx_tp = bars(raw / "twii.json", False)
ai = [c for c, r in uni.items() if r["theme_group"] not in ("其他", "金融", "電信與公用")]
cs, tps = {}, {}
for c in ai:
    p = sdir / (f"{c}.TW.json" if uni[c]["market"] == "twse" else f"{c}.TWO.json")
    cs[c], tps[c] = bars(p, True)
C, TP = pd.DataFrame(cs).sort_index(), pd.DataFrame(tps).sort_index()
H = (1, 2, 3, 5, 10)


def table(close: pd.Series, tp: pd.Series, label: str, rel_close=None, rel_tp=None):
    """Mean forward returns after events against all days; for the basket, each name's return averaged."""
    out = []
    dates = close.index
    for name, mask in (("night ≥ +1.5%", night >= 0.015), ("night ≤ −1.5%", night <= -0.015),
                       ("night ≥ +2.5%", night >= 0.025), ("night ≤ −2.5%", night <= -0.025)):
        ev = [d for d in night.index[mask] if d in dates]
        line = [f"{label:7} {name:14} n={len(ev):3}"]
        for kind, base in (("from close", close), ("from average", tp)):
            parts = []
            for h in H:
                fwd = close.shift(-h) / base - 1
                allm = fwd.mean()
                e = fwd.reindex(ev).dropna()
                if len(e) < 3:
                    parts.append(f"{h}d n/a")
                    continue
                ex = e - allm
                t = ex.mean() / (ex.std(ddof=1) / np.sqrt(len(ex)))
                cont = (np.sign(e - allm) == np.sign(night.reindex(e.index))).mean()
                parts.append(f"{h}d {ex.mean():+.2%}(t{t:+.1f},{cont:.0%})")
            line.append(f"  {kind:12} " + "  ".join(parts))
        out.append("\n".join(line))
    return "\n".join(out)


print(f"night sessions {len(night)} ({night.index.min().date()}..{night.index.max().date()}); TAIEX days {len(idx_c)}; "
      f"AI basket {C.shape[1]} names, {C.index.min().date()}..{C.index.max().date()}")
print("cells: horizon, mean excess over all days (t, share of events whose excess has the night's sign = continuation)\n")
print(table(idx_c, idx_tp, "TAIEX"))
ew_c = (C / C.shift(1)).mean(axis=1).fillna(1).cumprod()               # equal-weight daily rebalanced basket
ew_tp = ew_c.shift(1) * (TP / C.shift(1)).mean(axis=1)
print()
print(table(ew_c, ew_tp.reindex(ew_c.index), "AI eq-wt"))

# all days: does the night change predict the next days at all? slope of forward return on the night change
print("\nall days, slope of the forward TAIEX return on the night change (from the event day's close / average):")
for h in H:
    for kind, base in (("close", idx_c), ("average", idx_tp)):
        fwd = (idx_c.shift(-h) / base - 1).reindex(night.index)
        m = fwd.notna()
        b = np.polyfit(night[m], fwd[m], 1)[0]
        r = np.corrcoef(night[m], fwd[m])[0, 1]
        print(f"  {h:>2}d from {kind:7}: slope {b:+.2f}, corr {r:+.3f}")
# de-clustered: first big night in any 5 trading days
big = night[night.abs() >= 0.015]
first, last = [], None
pos = {d: i for i, d in enumerate(idx_c.index)}
for d in big.index:
    if d not in pos:
        continue
    if last is None or pos[d] - pos[last] >= 5:
        first.append(d)
    last = d
for h in (3, 5, 10):
    fwd = idx_c.shift(-h) / idx_c - 1
    ex = fwd.reindex(first).dropna() - fwd.mean()
    signed = ex * np.sign(night.reindex(ex.index))                       # > 0: continuation
    t = signed.mean() / (signed.std(ddof=1) / np.sqrt(len(signed)))
    print(f"de-clustered big nights (n={len(signed)}), {h}d after the close, excess in the night's direction: "
          f"{signed.mean():+.2%} (t {t:+.1f})")
