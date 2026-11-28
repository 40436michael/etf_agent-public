"""Fetch the weekly TDCC shareholder distribution (集保戶股權分散表) per stock, about 3 years, from 神秘金字塔
(norway.twsthr.info, one page per stock; its robots.txt sets no restriction). One request every 6 seconds; pages
already saved are skipped. Each page is parsed to <code>.csv: date, total lots, holders, >400-lot lots and %,
>400-lot holders, 400–600 / 600–800 / 800–1000 / >1000-lot holders, >1000-lot %, close.
usage: python -I -X utf8 fetch_holders.py UNIVERSE_CSV OUT_DIR"""
import csv
import re
import sys
import time
import urllib.request
from pathlib import Path

URL = "https://norway.twsthr.info/StockHolders.aspx?stock={code}"
COLS = ("date", "lots", "holders", "avg_lots", "big400_lots", "big400_pct", "big400_n", "n400_600", "n600_800",
        "n800_1000", "big1000_n", "big1000_pct", "close")
uni = [r["code"] for r in csv.DictReader(open(sys.argv[1], encoding="utf-8-sig"))]
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)


def parse(html: str) -> list[list[str]]:
    """The weekly rows: a date, then 12 numbers; the first row seen for a date wins (the page repeats some)."""
    text = re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ")
    rows, seen = [], set()
    for m in re.finditer(r"\b(20\d{6})\s+((?:[-\d,.]+\s+){11}[-\d,.]+)", text):
        if m.group(1) in seen:
            continue
        seen.add(m.group(1))
        rows.append([m.group(1)] + [x.replace(",", "") for x in m.group(2).split()])
    return rows


for i, code in enumerate(uni):
    f = out / f"{code}.csv"
    if f.exists():
        continue
    for attempt in range(3):
        try:
            req = urllib.request.Request(URL.format(code=code), headers={"User-Agent": "Mozilla/5.0"})
            html = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", errors="replace")
            rows = parse(html)
            with open(f, "w", encoding="utf-8", newline="\n") as fh:
                w = csv.writer(fh, lineterminator="\n")
                w.writerow(COLS)
                w.writerows(rows)
            print(code, len(rows), rows[-1][0] if rows else "-", rows[0][0] if rows else "-", flush=True)
            break
        except Exception as e:
            print(code, "retry", attempt, type(e).__name__, e, flush=True)
            time.sleep(60)
    time.sleep(6)
