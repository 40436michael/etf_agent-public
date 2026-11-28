"""Research only: January-September call calendars again with a two-digit month (MOPS answers a bare stub page to
month=1..9), merged into calls.csv. usage: python -I fetch2.py REPO_DIR OUT_DIR"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from agent.ingest.calls import URL, parse_calls  # noqa: E402
from agent.ingest.http import http_get  # noqa: E402

out = Path(sys.argv[2])
raw = out / "raw2"
raw.mkdir(exist_ok=True)
calls_csv = out / "calls.csv"
have = {tuple(r.values()) for r in csv.DictReader(open(calls_csv, encoding="utf-8"))}
new = []
for y in (2023, 2024, 2025, 2026):
    for m in range(1, 10):
        for mkt in ("sii", "otc"):
            p = raw / f"{mkt}_{y}{m:02d}.html"
            if not p.exists():
                p.write_bytes(http_get(URL.format(mkt=mkt, roc=y - 1911, month=f"{m:02d}"), min_interval=3.2))
            got = parse_calls(p.read_bytes(), f"mops.calls.{mkt}")
            rows = [(c.code, str(c.start), str(c.end), c.time, c.source) for c in got]
            new += [r for r in rows if r not in have]
            print(f"{mkt} {y}-{m:02d}: {len(got)} calls ({p.stat().st_size} B)", flush=True)
with open(calls_csv, "a", encoding="utf-8", newline="") as f:
    csv.writer(f, lineterminator="\n").writerows(sorted(set(new)))
print(f"added {len(set(new))}")
