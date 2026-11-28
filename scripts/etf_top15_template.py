"""Create inbox/active_etf_top15.csv: 15 blank rows for each of the 30 listed active ETFs.

Every run now refreshes the file from MoneyDJ's daily top-ten lists (agent/ingest/etf_holdings.py); fill by hand
only a fund it cannot fetch: as_of (YYYY-MM-DD), ticker (4-digit code; leave foreign holdings out) and weight
(a ratio, 0.095 = 9.5%) from the fund house's daily disclosure. A row with only as_of means no Taiwan holdings.
Usage: python scripts/etf_top15_template.py [--force]
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.config import load_paths, load_rules  # noqa: E402


def main() -> int:
    out = load_paths().inbox_dir / "active_etf_top15.csv"
    if out.exists() and "--force" not in sys.argv:
        print(f"{out} already exists; pass --force to overwrite")
        return 1
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["etf", "as_of", "ticker", "weight"])
        for etf in load_rules()["active_etfs"]:
            for _ in range(15):
                w.writerow([etf, "", "", ""])
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
