"""One-off: add the theme_group column to data/universe.csv from the 150-stock analysis themes.

The 18 themes in research/stock150/perf_150.csv collapse into the design's 12 groups (§6).
Usage: python scripts/add_theme_group.py
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNIVERSE = ROOT / "data" / "universe.csv"
PERF = ROOT / "research" / "stock150" / "perf_150.csv"

THEME_TO_GROUP = {
    "晶圓代工/封測": "晶圓與封測",
    "矽晶圓/半導體材料": "晶圓與封測",
    "IC設計/ASIC/IP": "IC 設計",
    "PCB/CCL/載板/材料": "PCB/CCL/載板",
    "散熱": "散熱與電源",
    "電源/重電/電池": "散熱與電源",
    "AI伺服器/ODM/PC/機構": "伺服器 ODM",
    "網通/光通訊/連接": "網通與光通訊",
    "記憶體/儲存": "記憶體",
    "被動元件": "被動元件",
    "半導體設備/測試介面/廠務": "測試介面與設備",
    "金融": "金融",
    "電信": "電信與公用",
    "光學/面板/光電": "其他",
    "電子通路": "其他",
    "航運": "其他",
    "傳產/內需": "其他",
    "生技/遊戲": "其他",
}


def main() -> int:
    with open(PERF, encoding="utf-8-sig", newline="") as f:
        theme = {r["code"]: r["theme"] for r in csv.DictReader(f)}
    with open(UNIVERSE, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = [c for c in reader.fieldnames if c != "theme_group"]
        rows = list(reader)
    cols.insert(cols.index("ai_exposure") + 1, "theme_group")
    for r in rows:
        r["theme_group"] = THEME_TO_GROUP[theme[r["code"]]]
    assert len(rows) == 150, len(rows)
    with open(UNIVERSE, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows, {len(set(THEME_TO_GROUP.values()))} groups")
    return 0


if __name__ == "__main__":
    sys.exit(main())
