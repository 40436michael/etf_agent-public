import os
"""TAIEX path analytics: monthly table, drawdowns, big days, rolling vol regimes. Also panel beta and short-horizon momentum/reversal test."""
import math, datetime as dt, statistics as st, csv

BASE = os.path.dirname(os.path.abspath(__file__)) + os.sep
cal = [1792627200] + [int(x) for x in open(BASE + 'raw/calendar_t.txt').read().strip().split(',')]
dates = [dt.datetime.fromtimestamp(t, dt.timezone.utc).date() for t in cal]
import sys
SRC = sys.argv[1] if len(sys.argv) > 1 else 'index.txt'   # index.txt = TAIEX, otc.txt = TPEx index
idx = [float(x) for x in open(BASE + 'raw/' + SRC).read().strip().split('|')[3].split(',')]
D = list(reversed(dates)); P = list(reversed(idx))  # oldest -> newest

# monthly closes
mclose = {}
for d, p in zip(D, P):
    mclose[(d.year, d.month)] = (d, p)
print('== Month-end closes and returns ==')
prev = None
for k in sorted(mclose):
    d, p = mclose[k]
    seg = [(dd, pp) for dd, pp in zip(D, P) if (dd.year, dd.month) == k]
    hi = max(seg, key=lambda x: x[1]); lo = min(seg, key=lambda x: x[1])
    rets = [math.log(seg[i][1] / seg[i - 1][1]) for i in range(1, len(seg))]
    vol = st.pstdev(rets) * math.sqrt(245) * 100 if len(rets) > 2 else float('nan')
    r = (p / prev - 1) * 100 if prev else float('nan')
    print(f"{k[0]}-{k[1]:02d} close {p:10.2f} ({d}) mret {r:6.2f}% hi {hi[1]:.0f}({hi[0]}) lo {lo[1]:.0f}({lo[0]}) ann.vol {vol:5.1f}%")
    prev = p

# drawdowns
peak, pk_d = P[0], D[0]; dds = []
cur = None
for d, p in zip(D, P):
    if p > peak:
        if cur and cur['dd'] < -0.05:
            dds.append(cur)
        peak, pk_d, cur = p, d, None
    dd = p / peak - 1
    if cur is None or dd < cur['dd']:
        cur = dict(peak_d=pk_d, peak=peak, trough_d=d, trough=p, dd=dd) if dd < 0 else cur
if cur and cur['dd'] < -0.05:
    cur['open'] = True; dds.append(cur)
print('\n== Drawdowns > 5% (close-to-close) ==')
for x in dds:
    rec = next((d for d, p in zip(D, P) if d > x['trough_d'] and p >= x['peak']), None)
    print(f"peak {x['peak_d']} {x['peak']:.0f} -> trough {x['trough_d']} {x['trough']:.0f}  {x['dd']*100:.1f}%  recovered {rec}")

# big days
r1 = [(D[i], P[i] / P[i - 1] - 1, P[i] - P[i - 1]) for i in range(1, len(P))]
print('\n== 8 worst days =='); [print(d, f"{r*100:.2f}%", f"{pt:.0f}") for d, r, pt in sorted(r1, key=lambda x: x[1])[:8]]
print('== 8 best days =='); [print(d, f"{r*100:.2f}%", f"{pt:.0f}") for d, r, pt in sorted(r1, key=lambda x: -x[1])[:8]]
print('days |r|>3%:', sum(1 for _, r, _ in r1 if abs(r) > 0.03), ' days |r|>2%:', sum(1 for _, r, _ in r1 if abs(r) > 0.02), ' of', len(r1))

# rolling 20d vol
lr = [math.log(P[i] / P[i - 1]) for i in range(1, len(P))]
print('\n== 20d realized vol (annualized) at month ends ==')
for k in sorted(mclose):
    d, _ = mclose[k]
    i = D.index(d)
    if i >= 20:
        print(k, f"{st.pstdev(lr[i-20:i])*math.sqrt(245)*100:.1f}%")
print('full-year vol', f"{st.pstdev(lr)*math.sqrt(245)*100:.1f}%")
print('1y return (2025-10-22 -> 2026-10-22):', f"{(P[-1]/P[D.index(dt.date(2025,10,22))]-1)*100:.2f}%", 'YTD:', f"{(P[-1]/P[D.index(dt.date(2025,12,31))]-1)*100:.2f}%")

# 24-trading-day window distribution (contest length)
w = 24
win = [P[i + w] / P[i] - 1 for i in range(len(P) - w)]
win_s = sorted(win)
print(f'\n== rolling {w}-day TAIEX returns: n={len(win)} min {win_s[0]*100:.1f}% p10 {win_s[len(win)//10]*100:.1f}% median {st.median(win)*100:.1f}% p90 {win_s[9*len(win)//10]*100:.1f}% max {win_s[-1]*100:.1f}%  share>0 {sum(1 for x in win if x>0)/len(win)*100:.0f}%')
