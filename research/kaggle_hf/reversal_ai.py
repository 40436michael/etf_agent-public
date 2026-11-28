"""Read-only: the agent's new-buy penalty targets the top 10% 5-day gainers among AI names. Did they lag afterwards?
usage: python -I reversal_ai.py DATA_DIR UNIVERSE_CSV"""
import csv, json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import pandas as pd
TPE = timezone(timedelta(hours=8))
data = Path(sys.argv[1])
uni = {r["code"]: r for r in csv.DictReader(open(sys.argv[2], encoding="utf-8"))}
ai = [c for c, r in uni.items() if r["ai_exposure"] in ("核心", "相關")]
closes, tps = {}, {}
for code in ai:
    info = uni[code]
    name = f"{code}.TW.json" if info["market"] == "twse" else f"{code}.TWO.json"
    res = json.loads((data / name).read_text(encoding="utf-8"))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"h": q["high"], "l": q["low"], "c": q["close"], "v": q["volume"], "a": adj},
                      index=pd.to_datetime([datetime.fromtimestamp(t, TPE).strftime("%Y-%m-%d") for t in res["timestamp"]]))
    df = df[~df.index.duplicated(keep="last")].dropna()
    df = df[df.v > 0]
    closes[code] = df.a
    tps[code] = (df.h + df.l + df.c) / 3 * (df.a / df.c)
C = pd.DataFrame(closes).sort_index().iloc[:-1]
TP = pd.DataFrame(tps).reindex(C.index)
ret5 = C / C.shift(5) - 1
print(f"AI names {len(ai)}; dates {C.index[70].date()}..{C.index[-1].date()}")
for h in (5, 10, 20):
    fwd = TP.shift(-(h + 1)) / TP.shift(-1) - 1
    xs = []
    for d in C.index[70::5]:
        x, y = ret5.loc[d], fwd.loc[d]
        m = x.notna() & y.notna()
        if m.sum() < 40:
            continue
        top = x[m] >= x[m].quantile(0.9)
        xs.append((d, y[m][top].mean() - y[m].mean()))
    s = pd.Series(dict(xs))
    step = max(1, h // 5)
    t = s.iloc[::step]
    half = len(s) // 2
    print(f"h={h:>2}d: top-10% 5d gainers vs AI avg {s.mean() * 100:+.2f}% (t {t.mean() / (t.std(ddof=1) / np.sqrt(len(t))):+.1f}, "
          f"hit {(s > 0).mean():.0%}, n {len(s)}); 1st half {s.iloc[:half].mean() * 100:+.2f}%, 2nd half {s.iloc[half:].mean() * 100:+.2f}%")
