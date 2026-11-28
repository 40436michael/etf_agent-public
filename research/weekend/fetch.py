"""Research only: BTC hourly (730 days) and daily TAIEX / SOX / TSM ADR from Yahoo into a scratch folder.
usage: python -I fetch.py REPO_DIR OUT_DIR"""
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from agent.ingest.http import http_get  # noqa: E402

out = Path(sys.argv[2])
U = "https://query1.finance.yahoo.com/v8/finance/chart/{s}?range={r}&interval={i}"
for sym, r, i, name in (("BTC-USD", "730d", "60m", "btc_1h"), ("^TWII", "3y", "1d", "twii"),
                        ("^SOX", "3y", "1d", "sox"), ("TSM", "3y", "1d", "tsm"), ("NQ=F", "3y", "1d", "nq")):
    body = http_get(U.format(s=sym.replace("^", "%5E").replace("=", "%3D"), r=r, i=i), min_interval=1.5)
    (out / f"{name}.json").write_bytes(body)
    print(name, len(body))
