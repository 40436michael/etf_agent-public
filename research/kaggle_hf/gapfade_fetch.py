"""Read-only: 2 years of daily OHLCV from Yahoo for the 150-stock universe plus ^TWII, ^SOX, TSM, NQ=F.
usage: python -I gapfade_fetch.py UNIVERSE_CSV OUT_DIR"""
import csv
import json
import sys
import time
import urllib.request
from pathlib import Path

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=3y&interval=1d&events=div%2Csplit&includeAdjustedClose=true"
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
syms = ["^TWII", "^SOX", "TSM", "NQ=F"]
for r in csv.DictReader(open(sys.argv[1], encoding="utf-8")):
    syms.append(f"{r['code']}.TW" if r["market"] == "twse" else f"{r['code']}.TWO")
bad = []
for s in syms:
    f = out / (s.replace("^", "_").replace("=", "_") + ".json")
    if f.exists() and f.stat().st_size > 1000:
        continue
    try:
        req = urllib.request.Request(URL.format(sym=s), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            f.write_bytes(resp.read())
    except Exception as e:
        bad.append((s, f"{type(e).__name__}: {e}"))
    time.sleep(0.5)
print("fetched", len(syms) - len(bad), "of", len(syms), "bad:", bad)
