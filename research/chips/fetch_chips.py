"""Fetch daily margin (融資融券) and securities-lending short sales (借券賣出) per stock from FinMind, no token
(about 300 requests an hour, so requests are spaced 12.5 s apart; a cached file is skipped).
A second process can take the list from the end ("reverse") so two of them share the hourly quota.
usage: python -I -X utf8 fetch_chips.py UNIVERSE_CSV OUT_DIR [START] [END] [DATASET,...] [reverse]"""
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

uni = [r["code"] for r in csv.DictReader(open(sys.argv[1], encoding="utf-8"))]
if len(sys.argv) > 6 and sys.argv[6] == "reverse":
    uni.reverse()
out = Path(sys.argv[2])
start = sys.argv[3] if len(sys.argv) > 3 else "2023-10-01"
end = sys.argv[4] if len(sys.argv) > 4 else "2026-10-30"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

DATASETS = sys.argv[5].split(",") if len(sys.argv) > 5 else ["TaiwanStockMarginPurchaseShortSale", "TaiwanDailyShortSaleBalances"]

for ds in DATASETS:
    (out / ds).mkdir(parents=True, exist_ok=True)
    for code in uni:
        fn = out / ds / f"{code}.json"
        if fn.exists():
            continue
        q = urllib.parse.urlencode({"dataset": ds, "data_id": code, "start_date": start, "end_date": end})
        for k in range(12):                 # HTTP 402 means the hourly quota is spent: wait it out
            try:
                req = urllib.request.Request(f"https://api.finmindtrade.com/api/v4/data?{q}", headers={"User-Agent": UA})
                body = urllib.request.urlopen(req, timeout=60).read()
                d = json.loads(body)
                if d.get("status") != 200:
                    raise RuntimeError(str(d)[:200])
                fn.write_bytes(body)
                print(ds, code, len(d["data"]), flush=True)
                break
            except Exception as e:
                print(ds, code, "retry", k, e, flush=True)
                time.sleep(600 if "402" in str(e) else 120)
        time.sleep(12.5)
