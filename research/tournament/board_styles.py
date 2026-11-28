"""Read-only: what the real student leaderboard says about the field's style. Per day: TAIEX, field median, 6th place,
and the cross-sectional correlation of team day returns between days (a field split by beta shows negative correlation
between an up day and a down day). Also the day returns of each day's top 6.
Day returns come from successive cum_return (the day-1 file's day_return field is all zero); TAIEX from the
production market panel.
usage: python -I -X utf8 board_styles.py RANKING_DIR AGENT_DATA_DIR"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

rank_dir, data = Path(sys.argv[1]), Path(sys.argv[2])
twii = pd.read_csv(data / "history" / "market_panel.csv", index_col=0).TAIEX.pct_change()

day_ret, cum = {}, {}
for f in sorted(rank_dir.glob("*.json")):
    d = json.loads(f.read_text(encoding="utf-8"))
    if not d["meta"].get("day"):
        continue
    date = d["meta"]["date"]
    st = [r for r in d["results"] if r["group"] == "student"]
    cum[date] = pd.Series({r["team"]: r["cum_return"] for r in st})
CUM = pd.DataFrame(cum)
G = 1 + CUM / 100
D = (G / G.shift(axis=1).fillna(1) - 1) * 100
print("day        teams  TAIEX   median  p90     6th-best day  ours")
for date in D:
    x = D[date].dropna()
    print(f"{date}  {len(x):5}  {twii.get(date, np.nan):+.2%}  {x.median():+.2f}%  {x.quantile(.9):+.2f}%  "
          f"{-np.sort(-x.values)[5]:+.2f}%      {D[date].get('TEAM_11291', np.nan):+.2f}%")
both = D.dropna()
print(f"\nteams present every day: {len(both)}")
print("cross-sectional Spearman correlation of day returns between days:")
print(both.rank().corr().round(2).to_string())
last = CUM.columns[-1]
top = CUM[last].dropna().sort_values(ascending=False)
print(f"\ntop 6 by cum return on {last}, their day returns (field median in the last row):")
print(D.loc[top.index[:6]].round(2).to_string())
print("median  " + "  ".join(f"{D[c].median():+.2f}" for c in D))
print("\nfield beta proxy: slope of team day return on TAIEX across days (only teams present every day):")
x = np.array([twii[c] * 100 for c in both.columns])
slopes = both.apply(lambda r: np.polyfit(x, r.values, 1)[0], axis=1)
print(f"  median {slopes.median():.2f}, p75 {slopes.quantile(.75):.2f}, p90 {slopes.quantile(.9):.2f}; "
      f"top-6 teams {', '.join(f'{slopes.get(t, np.nan):.2f}' for t in top.index[:6])}; ours {slopes.get('TEAM_11291', np.nan):.2f}")
