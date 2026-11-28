"""One-time backfill of ~400 calendar days of adjusted prices for the 150 stocks (Yahoo, plus 5371 from cnyes).

Usage: python scripts/backfill_history.py --end 2026-10-22
Writes <history_dir>/prices/{adj_close,close,value}.csv and checks three closes against the official quotes.
"""
import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.config import load_paths  # noqa: E402
from agent.features.history import backfill_yahoo  # noqa: E402
from agent.ingest.quotes import fetch_daily_quotes  # noqa: E402
from agent.universe import load_universe  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", required=True, type=date.fromisoformat)
    ap.add_argument("--days", type=int, default=400)
    a = ap.parse_args()
    paths, uni = load_paths(), load_universe()
    h, notes = backfill_yahoo(uni, a.end - timedelta(days=a.days), a.end, paths.snapshots_dir)
    h.save(paths.history_dir / "prices")
    print(f"saved {h.close.shape[1]} columns × {h.close.shape[0]} days to {paths.history_dir / 'prices'}")
    for n in notes:
        print("note:", n)
    quotes, _ = fetch_daily_quotes(a.end, paths.snapshots_dir)
    bad = 0
    for code in ("2330", "2317", "5274"):
        ours, official = h.close.at[a.end, code], quotes[code].close
        print(f"check {code}: history {ours} vs official {official}")
        bad += abs(ours - official) > 1e-6
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
