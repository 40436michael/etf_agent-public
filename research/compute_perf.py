import os
"""Compute 1y/6m/3m/1m returns, volatility, max drawdown for the price panel.

Input : raw/data.txt  (code|N|T0|closes newest->oldest), raw/calendar_t.txt (244 ts, 10/21/2026 -> 10/20/2025)
Output: universe_perf.csv, plus printed diagnostics.
Prices are raw closes (not adjusted for cash dividends); known corporate actions are adjusted via ADJ.
"""
import csv, math, datetime as dt
import statistics as st

BASE = os.path.dirname(os.path.abspath(__file__)) + os.sep
cal = [1792627200] + [int(x) for x in open(BASE + 'raw/calendar_t.txt').read().strip().split(',')]
dates = [dt.datetime.fromtimestamp(t, dt.timezone.utc).date() for t in cal]  # newest first, 245

# split / par-value adjustments: {code: (index_of_first_post_event_day_newest_first, ratio_old_to_new)}
ADJ = {}
try:
    exec(open(BASE + 'adjustments.py').read())
except FileNotFoundError:
    pass

uni = {r['code']: r for r in csv.DictReader(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'universe.csv'), encoding='utf-8'))}

series = {}
for line in open(BASE + 'raw/data.txt'):
    p = line.strip().split('|')
    if len(p) < 4:
        continue
    code, n, t0 = p[0], int(p[1]), int(p[2])
    c = [float(x) for x in p[3].split(',')]
    note = ''
    if len(c) != n:
        note = f'count mismatch (stated {n}, got {len(c)})'
    if len(c) < 245:
        note = (note + '; ' if note else '') + f'{len(c)} pts, aligned from newest'
    if code in ADJ:
        k, ratio = ADJ[code]
        c = [x if i < k else x / ratio for i, x in enumerate(c)]
        note = (note + '; ' if note else '') + f'adjusted pre-{dates[k-1]} by 1/{ratio}'
    series[code] = (c[:245], note)

def idx_on_or_before(d):
    for i, x in enumerate(dates):
        if x <= d:
            return i
    return None

i_1y = idx_on_or_before(dt.date(2025, 10, 22))
i_ytd = idx_on_or_before(dt.date(2025, 12, 31))

def ann_vol(c, n):
    r = [math.log(c[i] / c[i + 1]) for i in range(min(n, len(c) - 1))]
    return st.pstdev(r) * math.sqrt(245) if len(r) > 5 else float('nan')

def mdd(c, n):
    seg = list(reversed(c[:n + 1]))  # oldest -> newest
    peak, worst, pk_i, tr_i, best = seg[0], 0.0, 0, 0, (0, 0)
    for i, x in enumerate(seg):
        if x > peak:
            peak, pk_i = x, i
        dd = x / peak - 1
        if dd < worst:
            worst, best = dd, (pk_i, i)
    off = len(seg) - 1
    return worst, dates[off - best[0]], dates[off - best[1]]

rows, jumps = [], []
for code, (c, note) in series.items():
    for i in range(len(c) - 1):
        r = c[i] / c[i + 1] - 1
        if abs(r) > 0.105:
            jumps.append((code, dates[i], c[i + 1], c[i], round(r * 100, 1)))
            note = (note + '; ' if note else '') + f'{dates[i]} close-to-close {r*100:+.1f}% exceeds 10% limit (likely ex-div/ex-right or listing-period day; not adjusted)'
    L = len(c)
    g = lambda k: c[0] / c[k] - 1 if k is not None and k < L else float('nan')
    m1y, pk, tr = mdd(c, min(i_1y, L - 1))
    m3m, _, _ = mdd(c, 63)
    hi = max(c[:min(i_1y, L - 1) + 1])
    u = uni[code]
    rows.append(dict(code=code, name=u['name'], market=u['market'], sub_industry=u['sub_industry'],
                     ai_exposure=u['ai_exposure'], close_20261022=c[0],
                     ret_1m=g(21), ret_3m=g(63), ret_6m=g(126), ret_ytd=g(i_ytd), ret_1y=g(i_1y),
                     vol_20d=ann_vol(c, 20), vol_60d=ann_vol(c, 60), vol_1y=ann_vol(c, i_1y),
                     mdd_1y=m1y, mdd_1y_peak=pk, mdd_1y_trough=tr, mdd_3m=m3m,
                     dd_from_1y_high=c[0] / hi - 1, note=note))

rows.sort(key=lambda r: -r['ret_1y'])
fields = list(rows[0].keys())
with open(BASE + 'universe_perf.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    for r in rows:
        w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})

print('dates: 1m base', dates[21], '3m base', dates[63], '6m base', dates[126], 'ytd base', dates[i_ytd], '1y base', dates[i_1y])
print('JUMPS >10.5%:', jumps)
for r in rows:
    print(f"{r['code']} {r['name']:6s} 1y {r['ret_1y']*100:7.1f} ytd {r['ret_ytd']*100:6.1f} 6m {r['ret_6m']*100:6.1f} 3m {r['ret_3m']*100:6.1f} 1m {r['ret_1m']*100:6.1f} "
          f"v20 {r['vol_20d']*100:5.0f} v1y {r['vol_1y']*100:5.0f} mdd1y {r['mdd_1y']*100:6.1f} ({r['mdd_1y_peak']}->{r['mdd_1y_trough']}) mdd3m {r['mdd_3m']*100:6.1f} ddHi {r['dd_from_1y_high']*100:6.1f} {r['note']}")
