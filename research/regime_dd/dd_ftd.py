"""Read-only research: O'Neil distribution days and follow-through days on TAIEX, against the current regime score.
Rules as tradermonty/claude-trading-skills states them for the S&P 500 / NASDAQ, not tuned to TAIEX:
- distribution day: close down >= 0.2% on more volume than the day before; drops out after 25 sessions or once the
  index closes 5% above it; risk NORMAL d25 <= 2, CAUTION d25 >= 3, HIGH d25 >= 5 or d15 >= 3 or d5 >= 2,
  SEVERE d25 >= 6 or d15 >= 4 or (below the 21-day EMA or the 50-day MA and d25 >= 5)
- follow-through day: after a 3%+ fall from a high within 40 sessions with 3+ down days, day 1 is the first up day
  after the swing low; day 2-3 must not close below day 1's low; on day 4-10 a gain >= 1.25% on more volume
  than the day before; the rally resets when a close undercuts the swing low.
Volume: TWSE FMTQIK traded value (shares as a check). Day 1's low and the top-half-of-range day 1 come from Yahoo
^TWII where it has the bar.
usage: python -I dd_ftd.py FMTQIK_DIR TWII_JSON REPO_DIR DATA_DIR [shares]"""
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
fdir, twii, repo, data = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
VOL = "shares" if len(sys.argv) > 5 and sys.argv[5] == "shares" else "value"
sys.path.insert(0, repo)
import yaml  # noqa: E402
from agent.features.regime import compute_regime  # noqa: E402

rows = []
for p in sorted(fdir.glob("fmtqik_*.json")):
    for d, sh, val, _, close, _ in json.loads(p.read_text(encoding="utf-8"))["data"]:
        y, m, dd = (int(x) for x in d.split("/"))
        rows.append((date(y + 1911, m, dd), float(sh.replace(",", "")), float(val.replace(",", "")),
                     float(close.replace(",", ""))))
tw = pd.DataFrame(rows, columns=["d", "shares", "value", "close"]).drop_duplicates("d").set_index("d").sort_index()
res = json.loads(twii.read_text(encoding="utf-8"))["chart"]["result"][0]
q = res["indicators"]["quote"][0]
TPE = timezone(timedelta(hours=8))
yh = pd.DataFrame({"high": q["high"], "low": q["low"], "yclose": q["close"]},
                  index=[datetime.fromtimestamp(t, TPE).date() for t in res["timestamp"]]).dropna()
yh = yh[~yh.index.duplicated(keep="last")]
tw = tw.join(yh, how="left")
ok = tw.yclose.notna()
mism = (tw.yclose[ok] / tw.close[ok] - 1).abs()
print(f"TAIEX {tw.index[0]}..{tw.index[-1]}, {len(tw)} days; volume = {VOL}; Yahoo bars on {ok.sum()} days, "
      f"close mismatch max {mism.max():.4%}")
C, V = tw.close, tw[VOL]
ret = C.pct_change()

# ---- distribution days
dd_days = [d for d in tw.index[1:] if ret[d] <= -0.002 and V[d] > V.shift(1)[d]]
idx = {d: i for i, d in enumerate(tw.index)}
ema21, ma50 = C.ewm(span=21, adjust=False).mean(), C.rolling(50).mean()
risk = {}
for i, d in enumerate(tw.index):
    active = []
    for x in dd_days:
        age = i - idx[x]
        if age < 0 or age > 25:
            continue
        if age > 0 and C.iloc[idx[x] + 1:i + 1].max() >= C[x] * 1.05:
            continue
        active.append(age)
    d5, d15, d25 = (sum(a <= n for a in active) for n in (5, 15, 25))
    below = bool(C[d] < ema21[d] or (not np.isnan(ma50[d]) and C[d] < ma50[d]))
    lvl = "SEVERE" if d25 >= 6 or d15 >= 4 or (below and d25 >= 5) else \
          "HIGH" if d25 >= 5 or d15 >= 3 or d5 >= 2 else "CAUTION" if d25 >= 3 else "NORMAL"
    risk[d] = (lvl, d25)
risk = pd.DataFrame(risk, index=["level", "d25"]).T

# ---- follow-through days
ftd, state = [], {"low": None, "day1": None, "n": 0}
for i in range(1, len(tw)):
    d = tw.index[i]
    win = C.iloc[max(0, i - 40):i + 1]
    hi_pos = int(np.argmax(win.to_numpy()))
    seg = win.iloc[hi_pos:]
    corr = len(seg) > 1 and seg.min() <= win.iloc[hi_pos] * 0.97 and (seg.pct_change() < 0).sum() >= 3
    if state["low"] is not None and C[d] < state["low"]:
        state = {"low": None, "day1": None, "n": 0}           # undercut: the swing low moves down
    if state["day1"] is None:
        if corr and C[d] == seg.min():
            state = {"low": C[d], "day1": None, "n": 0}
        elif state["low"] is not None:
            top_half = not np.isnan(tw.high[d]) and tw.high[d] > tw.low[d] and \
                (C[d] - tw.low[d]) / (tw.high[d] - tw.low[d]) >= 0.5
            if ret[d] > 0 or top_half:
                state |= {"day1": d, "n": 1, "d1low": tw.low[d] if not np.isnan(tw.low[d]) else C[d]}
        continue
    state["n"] += 1
    n = state["n"]
    if n <= 3 and C[d] < state["d1low"]:
        state |= {"day1": None, "n": 0}
        continue
    if 4 <= n <= 10 and ret[d] >= 0.0125 and V[d] > V.iloc[i - 1]:
        ftd.append((d, n, ret[d], state["low"], state["day1"]))
        state = {"low": None, "day1": None, "n": 0}
    elif n > 10:
        state = {"low": None, "day1": None, "n": 0}

# ---- the current regime rule, replayed day by day (as-of day -> the regime it suggests for the next trade day)
cfg = yaml.safe_load(open(Path(repo) / "config" / "strategy.yaml", encoding="utf-8"))["regime_score"]
panel = pd.read_csv(data / "history" / "market_panel.csv", index_col=0)
panel.index = [date.fromisoformat(x) for x in panel.index]
reg, prev, since, last_dir = {}, None, None, None
order = {"risk_off": 0, "neutral": 1, "risk_on": 2}
for d in panel.index[30:]:
    r = compute_regime(panel, d, prev, since, last_dir, cfg)
    if prev is not None and r.suggested != prev:
        last_dir, since = (1 if order[r.suggested] > order[prev] else -1), 1
    else:
        since = (since or 0) + 1 if prev is not None else 1
    prev = r.suggested
    reg[d] = (r.suggested, r.score)
reg = pd.DataFrame(reg, index=["regime", "S"]).T

fwd20 = C.shift(-20) / C - 1
fwd10 = C.shift(-10) / C - 1


def table(by, label, mask=None):
    m = pd.Series(True, index=tw.index) if mask is None else mask
    g = pd.DataFrame({"k": by, "f20": fwd20, "f10": fwd10})[m].dropna()
    print(f"\n{label}: TAIEX next 10 / 20 days by level (overlapping windows, read the sign, not a t-stat)")
    for k, s in g.groupby("k"):
        print(f"  {k:9} {len(s):4} days  next 10d {s.f10.mean():+6.2%}  next 20d {s.f20.mean():+6.2%}  "
              f"20d up {(s.f20 > 0).mean():.0%}")


print(f"\ndistribution days: {len(dd_days)} of {len(tw) - 1} days ({len(dd_days) / (len(tw) - 1):.0%})")
print("risk level share of days: " + ", ".join(f"{k} {v:.0%}" for k, v in risk.level.value_counts(normalize=True).items()))
table(risk.level, "distribution-day risk, 2023-10..2026-10")
table(risk.level, "distribution-day risk, since 2025-10 (the regime replay's period)",
      pd.Series([d >= date(2025, 10, 20) for d in tw.index], index=tw.index))
table(reg.regime.reindex(tw.index), "current regime rule (replayed), since 2025-10")

print(f"\nfollow-through days: {len(ftd)}")
for d, n, r, low, d1 in ftd:
    f = [C.shift(-k)[d] / C[d] - 1 for k in (5, 10, 20)]
    rg = reg.regime.get(d, "-")
    print(f"  {d} day {n:2} {r:+.2%}  swing low {low:,.0f} (day 1 {d1}), {C[d] / low - 1:+.1%} off the low; "
          f"next 5/10/20d {f[0]:+.1%} / {f[1]:+.1%} / {f[2]:+.1%}; current rule that day: {rg}")

print("\nregime replay: spells of risk_off (as-of days), with TAIEX at the start and at the end")
spell = None
for d, r in reg.regime.items():
    if r == "risk_off" and spell is None:
        spell = d
    elif r != "risk_off" and spell is not None:
        end = reg.index[reg.index.get_loc(d) - 1]
        print(f"  {spell} .. {end} ({reg.index.get_loc(d) - reg.index.get_loc(spell)} days): TAIEX "
              f"{C.get(spell, float('nan')):,.0f} -> {C.get(end, float('nan')):,.0f}, left on {d} at {C.get(d, float('nan')):,.0f}")
        spell = None
if spell is not None:
    print(f"  {spell} .. still risk_off")

print("\nepisodes: peak and trough, and the first day each signal flagged them")
EPIS = [("2025-10 / 11 AI scare", date(2025, 10, 20), date(2025, 12, 31)),
        ("2026-02 / 03 war", date(2026, 2, 10), date(2026, 4, 30)),
        ("2026-06 / 07 drawdown", date(2026, 6, 10), date(2026, 8, 31)),
        ("2026-10 correction", date(2026, 9, 25), date(2026, 10, 30))]
for name, a, b in EPIS:
    w = C[(C.index >= a) & (C.index <= b)]
    pk = w[: w.idxmin()].idxmax()
    tr = w[pk:].idxmin()
    def first(cond, after):
        s = [d for d in w.index if d >= after and cond(d)]
        return s[0] if s else None
    hi = first(lambda d: risk.level[d] in ("HIGH", "SEVERE"), pk)
    sev = first(lambda d: risk.level[d] == "SEVERE", pk)
    off = first(lambda d: reg.regime.get(d) == "risk_off", pk)
    back = first(lambda d: reg.regime.get(d) in ("neutral", "risk_on"), off) if off else None
    on = first(lambda d: reg.regime.get(d) == "risk_on", tr)
    f = [x for x in ftd if pk <= x[0] <= b]
    def at(d):
        return f"{d} ({C[d] / C[pk] - 1:+.1%} vs peak, {C[d] / C[tr] - 1:+.1%} vs trough)" if d else "none"
    print(f"- {name}: peak {pk} {C[pk]:,.0f}, trough {tr} {C[tr]:,.0f} ({C[tr] / C[pk] - 1:+.1%})")
    print(f"    distribution HIGH first {at(hi)}; SEVERE first {at(sev)}")
    print(f"    current rule risk_off first {at(off)}; back to neutral {at(back)}; risk_on after trough {at(on)}")
    print(f"    follow-through day {at(f[0][0]) if f else 'none'}")
