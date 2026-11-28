"""One-time backfill of the regime-indicator panel (about 500 TWSE requests, roughly 27 minutes).

Usage: python scripts/backfill_market.py --end 2026-10-22
Writes <history_dir>/market_panel.csv and checks the last TAIEX close against FMTQIK.
"""
import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.config import load_paths  # noqa: E402
from agent.features.market_panel import build_market_panel  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", required=True, type=date.fromisoformat)
    ap.add_argument("--days", type=int, default=400)
    a = ap.parse_args()
    paths = load_paths()
    panel = build_market_panel(a.end - timedelta(days=a.days), a.end, paths.snapshots_dir)
    out = paths.history_dir / "market_panel.csv"
    panel.to_csv(out, index_label="date")
    print(f"saved {len(panel)} days to {out}")
    print(panel.tail(3).to_string())
    print("missing per column:", panel.isna().sum().to_dict())
    return 0 if a.end in panel.index else 1


if __name__ == "__main__":
    sys.exit(main())
