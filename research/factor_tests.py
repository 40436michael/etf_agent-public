import os
"""Small-sample factor checks on the 38-stock price panel (large caps from the 150 universe).

CAVEATS (printed in report): universe chosen by Jul-2026 market cap -> survivorship/look-ahead bias toward winners;
38 stocks only; raw closes (cash dividends not added back); overlapping or few periods -> low power.
"""
import math, datetime as dt, statistics as st, csv, random

BASE = os.path.dirname(os.path.abspath(__file__)) + os.sep
cal = [1792627200] + [int(x) for x in open(BASE + 'raw/calendar_t.txt').read().strip().split(',')]
dates = list(reversed([dt.datetime.fromtimestamp(t, dt.timezone.utc).date() for t in cal]))  # oldest->newest
ADJ = {}
_d_newest = list(reversed(dates))
exec(open(BASE + 'adjustments.py').read().replace('dates.index', '_d_newest.index'))
uni = {r['code']: r for r in csv.DictReader(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'universe.csv'), encoding='utf-8'))}

px = {}
for line in open(BASE + 'raw/data.txt'):
    p = line.strip().split('|')
    c = [float(x) for x in p[3].split(',')][:245]
    if p[0] in ADJ:
        k, ratio = ADJ[p[0]]
        c = [x if i < k else x / ratio for i, x in enumerate(c)]
    c = list(reversed(c))
    if len(c) < 245:
        c = [float('nan')] * (245 - len(c)) + c
    px[p[0]] = c
idx = list(reversed([float(x) for x in open(BASE + 'raw/index.txt').read().split('|')[3].split(',')]))
codes = sorted(px)
N = len(dates)

def ret(c, a, b):
    return c[b] / c[a] - 1

def rank(v):
    s = sorted(range(len(v)), key=lambda i: v[i])
    r = [0] * len(v)
    for k, i in enumerate(s):
        r[i] = k
    return r

def spearman(x, y):
    rx, ry = rank(x), rank(y)
    return st.correlation(rx, ry)

def ann_vol(c, a, b):
    r = [math.log(c[i] / c[i - 1]) for i in range(max(a, 0) + 1, b + 1)]
    r = [x for x in r if not math.isnan(x)]
    return st.pstdev(r) * math.sqrt(245)

print('== 1. Cross-sectional rank IC: past return (lookback L) vs next H-day return ==')
print('   rebalance every H days; IC = Spearman corr across', len(codes), 'stocks; t = mean/sd*sqrt(n)')
for H in (5, 10, 21):
    for L in (5, 21, 63, 126):
        ics = []
        t = max(L, 1)
        while t + H < N:
            past = [ret(px[c], t - L, t) for c in codes]
            fut = [ret(px[c], t, t + H) for c in codes]
            ics.append(spearman(past, fut))
            t += H
        m = st.mean(ics); sd = st.pstdev(ics)
        tstat = m / sd * math.sqrt(len(ics)) if sd > 0 else float('nan')
        print(f"   H={H:2d} L={L:3d}  n={len(ics):3d}  meanIC={m:+.3f}  t={tstat:+.2f}  hit(IC>0)={sum(1 for x in ics if x>0)/len(ics):.0%}")

print('\n== 2. Same test split by market regime (TAIEX return over the next H days > 0 or < 0), H=21, L=21 / 63 ==')
for L in (21, 63):
    up, dn = [], []
    t = L
    while t + 21 < N:
        past = [ret(px[c], t - L, t) for c in codes]
        fut = [ret(px[c], t, t + 21) for c in codes]
        ic = spearman(past, fut)
        (up if idx[t + 21] > idx[t] else dn).append(ic)
        t += 5   # overlapping, step 5 days (more samples, but autocorrelated)
    print(f"   L={L}: up-market windows n={len(up)} meanIC={st.mean(up):+.3f} | down-market windows n={len(dn)} meanIC={st.mean(dn):+.3f}  (overlapping windows; do not read t-stats)")

def episode(a_date, b_date, label, vol_lb=60):
    a = dates.index(a_date); b = dates.index(b_date)
    vols = {c: ann_vol(px[c], a - vol_lb, a) for c in codes}
    s = sorted(codes, key=lambda c: vols[c])
    k = len(s) // 3
    lo, hi = s[:k], s[-k:]
    rl = st.mean(ret(px[c], a, b) for c in lo); rh = st.mean(ret(px[c], a, b) for c in hi)
    ri = idx[b] / idx[a] - 1
    fin = [c for c in codes if uni[c]['sector'] == '金融保險']
    rf = st.mean(ret(px[c], a, b) for c in fin)
    r2330 = ret(px['2330'], a, b)
    ew = st.mean(ret(px[c], a, b) for c in codes)
    print(f"   {label:28s} {a_date}->{b_date}: TAIEX {ri*100:+6.1f}% | EW_all {ew*100:+6.1f}% | lowVol {rl*100:+6.1f}% | highVol {rh*100:+6.1f}% | fin {rf*100:+6.1f}% | 2330 {r2330*100:+6.1f}%")

print('\n== 3. Low-vol vs high-vol tercile (by trailing 60d vol before each episode) ==')
D = dt.date
episode(D(2026, 2, 26), D(2026, 3, 31), 'Mar war selloff')
episode(D(2026, 3, 31), D(2026, 5, 29), 'Apr-May rally')
episode(D(2026, 6, 22), D(2026, 7, 30), 'Jun-Jul drawdown')
episode(D(2026, 7, 30), D(2026, 9, 30), 'Aug-Sep rebound')
episode(D(2026, 10, 6), D(2026, 10, 22), 'Oct correction')
episode(D(2025, 11, 3), D(2025, 11, 21), 'Nov-25 AI scare (vol lb=9d)', vol_lb=9)

print('\n== 4. Group returns by period (equal-weight within panel group) ==')
groups = {
    'AI伺服器/ODM/機構': ['2317', '2382', '3231', '2356', '6669', '2357', '2059'],
    'ASIC/IC設計': ['2454', '5274', '3661'],
    'PCB/CCL/載板': ['2383', '3037', '8046', '1303'],
    '記憶體': ['2408', '2344'],
    '散熱': ['3017'],
    '網通': ['2345'],
    '電源': ['2308'],
    '被動元件': ['2327'],
    '測試設備/介面': ['7769', '2360'],
    '晶圓代工/封測': ['2330', '2303', '3711'],
    '金融': [c for c in codes if uni[c]['sector'] == '金融保險'],
    '其他(台塑化/中華電/漢唐/大立光)': ['6505', '2412', '2404', '3008'],
    '航運(長榮)': ['2603'],
    '重電(華城)': ['1519'],
}
periods = [(D(2025, 10, 22), D(2025, 12, 31), 'Q4-25(10/22起)'), (D(2025, 12, 31), D(2026, 3, 31), 'Q1-26'),
           (D(2026, 3, 31), D(2026, 6, 30), 'Q2-26'), (D(2026, 6, 30), D(2026, 9, 30), 'Q3-26'),
           (D(2026, 9, 30), D(2026, 10, 22), 'Q4-26 QTD'), (D(2025, 10, 22), D(2026, 10, 22), '1y')]
hdr = 'group'.ljust(30) + ''.join(p[2].rjust(15) for p in periods)
print(hdr)
for g, cs in groups.items():
    row = g.ljust(30)
    for a_d, b_d, _ in periods:
        a = dates.index(a_d); b = dates.index(b_d)
        row += f"{st.mean(ret(px[c], a, b) for c in cs)*100:+14.1f}%"
    print(row, f"(n={len(cs)})")
row = 'TAIEX'.ljust(30)
for a_d, b_d, _ in periods:
    a = dates.index(a_d); b = dates.index(b_d)
    row += f"{(idx[b]/idx[a]-1)*100:+14.1f}%"
print(row)

print('\n== 5. Beta to TAIEX (daily, 1y) and downside capture on TAIEX down days ==')
ir = [idx[i] / idx[i - 1] - 1 for i in range(1, N)]
out = []
for c in codes:
    r = [px[c][i] / px[c][i - 1] - 1 for i in range(1, N)]
    pairs = [(a, b) for a, b in zip(ir, r) if not math.isnan(b)]
    x = [a for a, _ in pairs]; y = [b for _, b in pairs]
    beta = st.covariance(x, y) / st.variance(x)
    dn = [(a, b) for a, b in pairs if a < -0.02]
    dcap = st.mean(b for _, b in dn) / st.mean(a for a, _ in dn)
    out.append((c, uni[c]['name'], beta, dcap))
for c, n, b, d in sorted(out, key=lambda z: z[2]):
    print(f"   {c} {n:6s} beta {b:4.2f}  downside capture(TAIEX<-2% days) {d:4.2f}")

print('\n== 6. Contest-length (24d) windows: cross-sectional dispersion ==')
disp = []
for t in range(1, N - 24, 5):
    rs = [ret(px[c], t, t + 24) for c in codes]
    disp.append(st.pstdev(rs))
print(f"   median cross-sectional sd of 24d returns: {st.median(disp)*100:.1f}%  (min {min(disp)*100:.1f}%, max {max(disp)*100:.1f}%)")
