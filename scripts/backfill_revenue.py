"""Backfill the monthly revenue panel (25 months × 4 MOPS pages, about 6 minutes at 3 s per request).

Usage: python scripts/backfill_revenue.py --asof 2026-10-26
"""
import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.config import load_paths, load_strategy  # noqa: E402
from agent.ingest.revenue import update_revenue_panel  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", required=True, type=date.fromisoformat)
    a = ap.parse_args()
    paths, strategy = load_paths(), load_strategy()
    panel = update_revenue_panel(paths.history_dir / "revenue.csv", a.asof, strategy["revenue_months"],
                                 paths.snapshots_dir)
    first, last = panel.index[0], panel.index[-1]
    print(f"revenue panel: {len(panel)} months ({first}..{last}), {panel.shape[1]} companies")
    print("2330 latest:", panel.loc[last, "2330"], "thousand NTD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
