"""Fetch TAIFEX daily TX futures reports (day and after-hours sessions), one month per request, and Yahoo ^TWII
daily bars. usage: python -I fetch.py OUT_DIR START_YYYY-MM END_YYYY-MM (run from the repo root)"""
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from agent.ingest.http import UA, _context

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
y0, m0 = map(int, sys.argv[2].split("-"))
y1, m1 = map(int, sys.argv[3].split("-"))
y, m = y0, m0
while (y, m) <= (y1, m1):
    first = date(y, m, 1)
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    f = out / f"tx_{y}{m:02d}.csv"
    if not f.exists():
        data = urllib.parse.urlencode({"down_type": "1", "commodity_id": "TX", "commodity_id2": "",
                                       "queryStartDate": f"{first:%Y/%m/%d}", "queryEndDate": f"{last:%Y/%m/%d}"}).encode()
        req = urllib.request.Request("https://www.taifex.com.tw/cht/3/futDataDown", data=data,
                                     headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"})
        body = urllib.request.urlopen(req, timeout=60, context=_context(True)).read()
        text = body.decode("big5", errors="replace")
        if not text.startswith("交易日期"):
            print(f"{y}-{m:02d}: no CSV ({len(body)} bytes)")
        else:
            f.write_text(text, encoding="utf-8")
            print(f"{y}-{m:02d}: {len(text.splitlines())} rows")
        time.sleep(1.5)
    y, m = (y + (m == 12), m % 12 + 1)
req = urllib.request.Request("https://query1.finance.yahoo.com/v8/finance/chart/%5ETWII?range=6y&interval=1d",
                             headers={"User-Agent": "Mozilla/5.0"})
(out / "twii.json").write_bytes(urllib.request.urlopen(req, timeout=60).read())
print("twii saved")
