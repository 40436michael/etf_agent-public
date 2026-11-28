"""Read-only: the price factors' IC20 by the regime the live rule would have chosen each day (replayed on the
production market panel with the agent's own compute_regime, as research/regime_dd/dd_ftd.py does).
usage: python -I regime_ic.py REPO_DIR DATA_DIR IC_DIR"""
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

sys.stdout.reconfigure(encoding="utf-8")
repo, data, icdir = (Path(x) for x in sys.argv[1:4])
sys.path.insert(0, str(repo))
from agent.features.regime import compute_regime  # noqa: E402

cfg = yaml.safe_load((repo / "config" / "strategy.yaml").read_text(encoding="utf-8"))["regime_score"]
panel = pd.read_csv(data / "history" / "market_panel.csv", index_col=0)
panel.index = [date.fromisoformat(x) for x in panel.index]
reg, prev, since, last_dir = {}, None, None, None
order = {"risk_off": 0, "neutral": 1, "risk_on": 2}
for d in panel.index[30:]:
    r = compute_regime(panel, d, prev, since, last_dir, cfg)
    if prev is not None and r.suggested != prev:
        last_dir, since = (1 if order[r.suggested] > order[prev] else -1), 0
    elif since is not None:
        since += 1
    prev = r.suggested
    reg[d] = r.suggested
reg = pd.Series(reg)
print(f"replayed {reg.index[0]} .. {reg.index[-1]}: " + ", ".join(f"{k} {v}" for k, v in reg.value_counts().items()))
for f in sorted(icdir.glob("ic_*.csv")):
    ic = pd.read_csv(f, index_col=0)
    ic.index = [date.fromisoformat(x[:10]) for x in ic.index]
    j = ic.join(reg.rename("regime"), how="inner").dropna(subset=["regime"])
    print(f"\n{f.stem} ({len(j)} days with an IC20 and a regime, {j.index[0]} .. {j.index[-1]}); live momentum weights "
          f"risk_on 0.25, neutral 0.10, risk_off 0")
    for k in ("risk_on", "neutral", "risk_off"):
        g = j[j.regime == k]
        if len(g):
            print(f"  {k:9} n {len(g):3} (spells {((j.regime == k) & (j.regime.shift() != k)).sum():2})  combo {g.combo.mean():+.3f}  "
                  f"current {g.current.mean():+.3f}  group {g.group.mean():+.3f}  mr120 {g.mr120.mean():+.3f}")
