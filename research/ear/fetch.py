"""Research only: past earnings-call calendars and older YTD EPS from MOPS, with the agent's own fetchers, into a
scratch store (never the production data folder).
usage: python -I fetch.py REPO_DIR OUT_DIR"""
import csv
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from agent.ingest.calls import fetch_calls, months_for  # noqa: E402
from agent.ingest.earnings import fetch_ytd_eps  # noqa: E402

out = Path(sys.argv[2])
store = out / "store"
calls_csv, eps_csv = out / "calls.csv", out / "eps_ytd_2021_2022.csv"
if not calls_csv.exists():
    calls, _ = fetch_calls(months_for(date(2023, 1, 1), date(2026, 10, 1)), store)
    with open(calls_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["code", "start", "end", "time", "source"])
        w.writerows([c.code, c.start, c.end, c.time, c.source] for c in calls)
    print(f"calls: {len(calls)}", flush=True)
if not eps_csv.exists():
    rows = []
    for y in (2021, 2022):
        for s in (1, 2, 3, 4):
            vals, _ = fetch_ytd_eps(y, s, store)
            rows += [[f"{y}Q{s}", c, v] for c, v in sorted(vals.items())]
            print(f"{y}Q{s}: {len(vals)}", flush=True)
    with open(eps_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["season", "code", "eps"])
        w.writerows(rows)
