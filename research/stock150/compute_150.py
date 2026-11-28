"""Per-stock metrics for the 150-stock universe -> perf_150.csv (UTF-8 with BOM) and out/panel.json.

Inputs (run the fetch_*.py scripts and validate.py first):
  raw/yahoo/*.json        daily OHLCV + adjclose (split + cash-dividend adjusted)
  raw/cnyes/TSE01.json    TAIEX (identical to Yahoo ^TWII on every overlapping day; Yahoo lacks 10/21-10/22)
  raw/cnyes/OTC01.json    TPEx index (Yahoo has no TPEx index)
  raw/cnyes/5371.json     中光電 (predecessor of 3718 中光電投控, 1:1 share swap)
  raw/finmind_rev/*.json  monthly revenue
  raw/flows/*.json        TWSE T86 / TPEx daily institutional net buy (shares)
  raw/val/*.json          TWSE BWIBBU_d / TPEx peQryDate (PE, PB, yield)
  patches.csv             official closes replacing Yahoo zero-volume forward-filled bars

Conventions
  * Returns and risk use the adjusted close; 'close_raw' is the actual traded close on 10/22.
  * Volatility = population stdev of daily log returns x sqrt(245) (same as the earlier review).
  * Daily returns spanning a gap in a stock's own data (suspension, listing) are excluded from vol/beta.
  * Zero-volume bars whose OHLC equal the previous close are treated as non-trading days.
"""
import csv, json, math, os, sys, statistics as st, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_universe, load_yahoo, load_cnyes, ysym, num, RAW, BASE, ROOT, TZ

D = dt.date
OUT = os.path.join(BASE, 'out')
os.makedirs(OUT, exist_ok=True)
ANN = math.sqrt(245)

# ---------------------------------------------------------------- calendar and indices
TSE = load_cnyes('TSE01')
OTC = load_cnyes('OTC01')
CAL = TSE['dates']
assert CAL[-1] == D(2026, 10, 22), CAL[-1]
assert OTC['dates'] == CAL, 'TSE01 and OTC01 calendars differ'
IX = {d: i for i, d in enumerate(CAL)}
N = len(CAL)
T = N - 1                                   # index of 2026-10-22


def idx_on_or_before(d):
    while d not in IX:
        d -= dt.timedelta(days=1)
    return IX[d]


B1Y = idx_on_or_before(D(2025, 10, 22))
BYTD = idx_on_or_before(D(2025, 12, 31))
B1M, B3M, B6M = T - 21, T - 63, T - 126
QB = {'q4_25': (B1Y, BYTD), 'q1_26': (BYTD, idx_on_or_before(D(2026, 3, 31))),
      'q2_26': (idx_on_or_before(D(2026, 3, 31)), idx_on_or_before(D(2026, 6, 30))),
      'q3_26': (idx_on_or_before(D(2026, 6, 30)), idx_on_or_before(D(2026, 9, 30))),
      'q4_26td': (idx_on_or_before(D(2026, 9, 30)), T)}
WIN = {  # TAIEX turning points from 台股近一年回顧 §2.2
    'stress_0226_0331': (D(2026, 2, 26), D(2026, 3, 31)),
    'stress_0622_0730': (D(2026, 6, 22), D(2026, 7, 30)),
    'stress_1006_1022': (D(2026, 10, 6), D(2026, 10, 22)),
    'rebound_0331_0622': (D(2026, 3, 31), D(2026, 6, 22)),
    'rebound_0730_1006': (D(2026, 7, 30), D(2026, 10, 6)),
}
WIN_I = {k: (IX[a], IX[b]) for k, (a, b) in WIN.items()}

# ---------------------------------------------------------------- special cases
LISTING = {'7828': D(2026, 4, 22)}   # TPEx listing (official table starts 4/22*); earlier Yahoo bars are emerging-board (興櫃) trades
# Zero-volume flat Yahoo bars that the official TWSE/TPEx tables confirm as no-trade days (validate.py)
NO_TRADE_CONFIRMED = {'2884': ['2025-11-05'], '2207': ['2025-12-18'], '3665': ['2026-06-10'], '3491': ['2026-07-15'],
                      '8932': ['2026-02-25..2026-03-06 (par-value change NT$10->5)']}
TRANSFER = {'7769': 'moved TPEx->TWSE 2025-11-27 (first TWSE day had no price limit); earlier bars are TPEx trades'}
SPLICE_3718 = True                   # 5371 中光電 -> 3718 中光電投控, 1:1 swap, 5371 last trade 8/21, 3718 from 9/3
DIV_5371 = (D(2026, 6, 17), 0.5)     # cash dividend NT$0.5, ex-date 6/17 (cnyes 5371 prices are unadjusted)


def load_patches():
    fn = os.path.join(BASE, 'patches.csv')
    p = {}
    if os.path.exists(fn):
        for r in csv.DictReader(open(fn, encoding='utf-8')):
            p.setdefault(r['code'], {})[D.fromisoformat(r['date'])] = (float(r['close']), float(r['volume']))
    return p


PATCHES = load_patches()


def split_factor_after(splits, day):
    f = 1.0
    for d, (a, b) in splits.items():
        if d > day:
            f *= a / b
    return f


def aligned(code, market):
    """Return dict of arrays over CAL: adj, close_raw (true traded close), value (NT$ traded), notes."""
    adj, raw, val, cs = [None] * N, [None] * N, [None] * N, [None] * N   # cs: split-adjusted, no cash dividends
    notes = []
    s = load_yahoo(code + ('.TW' if market == 'twse' else '.TWO'))
    patch = PATCHES.get(code, {})
    prev_c = None
    for i, d in enumerate(s['dates']):
        if d not in IX:
            notes.append(f'Yahoo bar on non-trading day {d} dropped')
            continue
        c, a, v = s['close'][i], s['adj'][i], s['vol'][i]
        flat = v == 0 and prev_c is not None and s['open'][i] == s['high'][i] == s['low'][i] == c == prev_c
        prev_c = c
        if d in patch:
            oc, ov = patch[d]
            f = split_factor_after(s['splits'], d)
            factor = a / c                       # adj/close on the forward-filled bar = factor of prior day
            c, a, v = oc / f, oc / f * factor, ov * f
            notes.append(f'{d} patched with official close {oc:g}')
        elif flat:
            continue                             # non-trading (suspension or Yahoo fill)
        if code in LISTING and d < LISTING[code]:
            continue
        j = IX[d]
        f = split_factor_after(s['splits'], d)
        adj[j], raw[j], val[j], cs[j] = a, c * f, c * v, c  # close*vol is invariant to Yahoo's split scaling
    if code == '3718' and SPLICE_3718:
        cz = load_cnyes('5371')
        dj = json.load(open(os.path.join(RAW, 'cnyes', '5371.json'), encoding='utf-8'))['data']
        vol = {dt.datetime.fromtimestamp(t, TZ).date(): v for t, v in zip(dj['t'], dj['v'])}
        exd, amt = DIV_5371
        pre = [c for d, c in zip(cz['dates'], cz['close']) if d < exd][-1]
        k = 1 - amt / pre
        for d, c in zip(cz['dates'], cz['close']):
            if d in IX and adj[IX[d]] is None:
                j = IX[d]
                adj[j] = c * (k if d < exd else 1.0)
                raw[j] = cs[j] = c
                val[j] = c * vol.get(d, 0) * 1000     # cnyes volume is in lots of 1,000 shares
        notes.append('spliced with 5371 中光電 (1:1 swap) before 2026-09-03; 5371 adjusted for NT$0.5 dividend 6/17')
    if code in LISTING:
        notes.append(f'listed {LISTING[code]}; earlier emerging-board prices excluded')
    return {'adj': adj, 'raw': raw, 'val': val, 'cs': cs, 'notes': notes, 'splits': s['splits'], 'divs': s['divs']}


def at(arr, i, maxback=5):
    """Last available value at or before index i (within maxback trading days)."""
    for k in range(i, max(i - maxback - 1, -1), -1):
        if arr[k] is not None:
            return arr[k]
    return None


def ret(arr, i0, i1):
    a, b = at(arr, i0), at(arr, i1)
    return b / a - 1 if a and b else None


def daily_rets(arr, i0, i1, log=False):
    """Returns for days i in (i0, i1] where both i-1 and i are present. Dict i -> r."""
    out = {}
    for i in range(i0 + 1, i1 + 1):
        if arr[i] is not None and arr[i - 1] is not None:
            out[i] = math.log(arr[i] / arr[i - 1]) if log else arr[i] / arr[i - 1] - 1
    return out


def vol(arr, n, end=T):
    r = list(daily_rets(arr, end - n, end, log=True).values())
    return st.pstdev(r) * ANN if len(r) >= max(10, n // 2) else None


def mdd(arr, i0, i1):
    peak = pk = None
    worst, res = 0.0, (0.0, None, None)
    for i in range(i0, i1 + 1):
        x = arr[i]
        if x is None:
            continue
        if peak is None or x > peak:
            peak, pk = x, i
        dd = x / peak - 1
        if dd < worst:
            worst, res = dd, (dd, CAL[pk], CAL[i])
    return res


def beta_corr(arr, mkt, i0, i1):
    rs, rm = daily_rets(arr, i0, i1), daily_rets(mkt, i0, i1)
    ks = [k for k in rs if k in rm]
    if len(ks) < 40:
        return None, None, None
    x = [rm[k] for k in ks]
    y = [rs[k] for k in ks]
    mx, my = st.fmean(x), st.fmean(y)
    cov = sum((a - mx) * (b - my) for a, b in zip(x, y)) / len(ks)
    vx = sum((a - mx) ** 2 for a in x) / len(ks)
    vy = sum((b - my) ** 2 for b in y) / len(ks)
    down = [k for k in ks if rm[k] < -0.02]
    dc = (st.fmean([rs[k] for k in down]) / st.fmean([rm[k] for k in down])) if len(down) >= 5 else None
    return cov / vx, cov / math.sqrt(vx * vy), dc


def ma(arr, n, end=T):
    v = [x for x in arr[end - n + 1:end + 1] if x is not None]
    return st.fmean(v) if len(v) >= n * 0.8 else None


# ---------------------------------------------------------------- revenue
def load_revenue(code):
    fn = os.path.join(RAW, 'finmind_rev', code + '.json')
    if not os.path.exists(fn):
        return {}
    d = json.load(open(fn, encoding='utf-8'))
    rev = {(r['revenue_year'], r['revenue_month']): r['revenue'] for r in d.get('data', []) if r.get('revenue')}
    if code == '3718':   # holding company formed 2026-09-03 from 5371 中光電 (1:1); fill earlier months from 5371
        for k, v in load_revenue('5371').items():
            rev.setdefault(k, v)
    return rev


def months_back(y, m, k):
    m2 = m - k
    while m2 <= 0:
        m2 += 12
        y -= 1
    return y, m2


def rev_stats(rev, y, m):
    """Revenue stats as of revenue month (y, m)."""
    def s(months):
        a = [rev.get(x) for x in months]
        return sum(a) if all(v is not None for v in a) else None
    cur = [months_back(y, m, k) for k in range(3)]
    prv = [months_back(y, m, k) for k in range(3, 6)]
    ly = lambda ms: [(yy - 1, mm) for yy, mm in ms]
    out = {}
    a, b = rev.get((y, m)), rev.get((y - 1, m))
    out['rev_yoy_1m'] = a / b - 1 if a and b and b > 0 else None
    a, b = s(cur), s(ly(cur))
    out['rev_yoy_3m'] = a / b - 1 if a and b and b > 0 else None
    a, b = s(prv), s(ly(prv))
    out['rev_yoy_prev3m'] = a / b - 1 if a and b and b > 0 else None
    out['rev_accel'] = (out['rev_yoy_3m'] - out['rev_yoy_prev3m']) if out['rev_yoy_3m'] is not None and out['rev_yoy_prev3m'] is not None else None
    ytd = [(y, k) for k in range(1, m + 1)]
    a, b = s(ytd), s(ly(ytd))
    out['rev_yoy_ytd'] = a / b - 1 if a and b and b > 0 else None
    last12 = [rev.get(months_back(y, m, k)) for k in range(1, 13)]
    out['rev_12m_high'] = (1 if rev.get((y, m)) and all(v is not None for v in last12) and rev[(y, m)] >= max(last12) else 0) if rev.get((y, m)) else None
    return out


# ---------------------------------------------------------------- flows and valuation
def load_flows():
    """code -> {cal_index: (foreign_net_shares, trust_net_shares)}"""
    fl = {}
    folder = os.path.join(RAW, 'flows')
    for fn in sorted(os.listdir(folder)):
        mkt, ymd = fn[:-5].split('_')
        d = D(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:]))
        if d not in IX:
            continue
        j = json.load(open(os.path.join(folder, fn), encoding='utf-8'))
        if mkt == 'twse':
            for r in j['data']:
                fl.setdefault(r[0].strip(), {})[IX[d]] = ((num(r[4]) or 0) + (num(r[7]) or 0), num(r[10]) or 0)
        else:
            for r in j['tables'][0]['data']:
                fl.setdefault(r[0].strip(), {})[IX[d]] = (num(r[10]) or 0, num(r[13]) or 0)
    return fl


def load_val():
    v = {}
    for fn in os.listdir(os.path.join(RAW, 'val')):
        j = json.load(open(os.path.join(RAW, 'val', fn), encoding='utf-8'))
        if fn.startswith('twse'):
            for r in j['data']:   # code,name,close,yield,div_year,PE,PB,fin_q
                v[r[0].strip()] = (num(r[5]), num(r[6]), num(r[3]))
        else:
            for r in j['tables'][0]['data']:   # code,name,PE,dps,div_year,yield,PB,fin_q
                v[r[0].strip()] = (num(r[2]), num(r[6]), num(r[5]))
    return v


# ---------------------------------------------------------------- main
def main():
    uni = load_universe()
    flows = load_flows() if os.path.isdir(os.path.join(RAW, 'flows')) else {}
    flow_days = sorted({i for f in flows.values() for i in f})
    valu = load_val() if os.path.isdir(os.path.join(RAW, 'val')) else {}
    twii, tpex = TSE['close'], OTC['close']
    rows, panel = [], {'cal': [d.isoformat() for d in CAL], 'TAIEX': twii, 'TPEX': tpex, 'stocks': {}}

    idx_row = {}
    for name, arr in (('TAIEX', twii), ('TPEX', tpex)):
        idx_row[name] = {
            'ret_1m': ret(arr, B1M, T), 'ret_3m': ret(arr, B3M, T), 'ret_6m': ret(arr, B6M, T),
            'ret_ytd': ret(arr, BYTD, T), 'ret_1y': ret(arr, B1Y, T)}
        for q, (a, b) in QB.items():
            idx_row[name][q] = ret(arr, a, b)
        for w, (a, b) in WIN_I.items():
            idx_row[name][w] = ret(arr, a, b)
        idx_row[name]['vol_20d'] = vol(arr, 20)
        idx_row[name]['vol_60d'] = vol(arr, 60)
        idx_row[name]['vol_1y'] = vol(arr, T - B1Y)
        m = mdd(arr, B1Y, T)
        idx_row[name].update({'mdd_1y': m[0], 'mdd_peak': m[1], 'mdd_trough': m[2],
                              'dd_from_1y_high': arr[T] / max(arr[B1Y:T + 1]) - 1})
        for n_ in (20, 60, 120):
            idx_row[name][f'px_vs_ma{n_}'] = arr[T] / ma(arr, n_) - 1

    for r in uni:
        code, mkt = r['code'], r['market']
        s = aligned(code, mkt)
        adj, raw, val = s['adj'], s['raw'], s['val']
        bench = twii if mkt == 'twse' else tpex
        o = {k: r[k] for k in ('code', 'name', 'market', 'list_rank', 'sector', 'sub_industry', 'ai_exposure')}
        o['theme'] = THEME[code]
        first = next(i for i in range(N) if adj[i] is not None)
        o['first_date'] = CAL[first].isoformat()
        o['n_bars_1y'] = sum(1 for i in range(B1Y + 1, T + 1) if adj[i] is not None)
        o['n_bars_index_1y'] = T - B1Y
        o['close_raw'] = raw[T]
        o['adj_close'] = adj[T]
        for h, b in (('1m', B1M), ('3m', B3M), ('6m', B6M), ('ytd', BYTD), ('1y', B1Y)):
            rr = ret(adj, b, T) if first <= b else None
            o[f'ret_{h}'] = rr
            o[f'xs_{h}_mkt'] = rr - ret(bench, b, T) if rr is not None else None
            o[f'xs_{h}_twii'] = rr - ret(twii, b, T) if rr is not None else None
        o['ret_1y_price'] = ret(s['cs'], B1Y, T) if first <= B1Y else None   # split/stock-div adjusted, no cash dividends
        for q, (a, b) in QB.items():
            o[q] = ret(adj, a, b) if first <= a else None
        for w, (a, b) in WIN_I.items():
            o[w] = ret(adj, a, b) if first <= a else None
        o['vol_20d'] = vol(adj, 20)
        o['vol_60d'] = vol(adj, 60)
        o['vol_1y'] = vol(adj, T - max(B1Y, first))
        i0 = max(B1Y, first)
        m = mdd(adj, i0, T)
        o['mdd_1y'], o['mdd_peak'], o['mdd_trough'] = m[0], m[1] and m[1].isoformat(), m[2] and m[2].isoformat()
        win = [x for x in adj[i0:T + 1] if x is not None]
        hi = max(win)
        o['high_1y_date'] = CAL[i0 + [x if x is not None else -1 for x in adj[i0:T + 1]].index(hi)].isoformat()
        o['dd_from_1y_high'] = adj[T] / hi - 1
        b_, c_, dcap = beta_corr(adj, twii, i0, T)
        o['beta_1y'], o['corr_1y'], o['down_capture_2pct'] = b_, c_, dcap
        for n_ in (20, 60, 120):
            mv = ma(adj, n_)
            o[f'px_vs_ma{n_}'] = adj[T] / mv - 1 if mv else None
        o['mom_12_1'] = ret(adj, B1Y, B1M) if first <= B1Y else None
        o['mom_6_1'] = ret(adj, B6M, B1M) if first <= B6M else None
        v20 = [x for x in val[T - 19:T + 1] if x is not None]
        v60 = [x for x in val[T - 59:T + 1] if x is not None]
        o['adv20_ntd_m'] = st.fmean(v20) / 1e6 if v20 else None
        o['adv60_ntd_m'] = st.fmean(v60) / 1e6 if v60 else None
        # revenue
        rev = load_revenue(code)
        if rev:
            ym = max(rev)
            o['rev_latest_month'] = f'{ym[0]}-{ym[1]:02d}'
            o.update(rev_stats(rev, *ym))
        # flows (net buy value / traded value over window)
        f = flows.get(code, {})
        for n_ in (20, 60):
            days = flow_days[-n_:] if len(flow_days) >= n_ else []
            if days and f:
                tv = sum(val[i] or 0 for i in days)
                fv = sum(f.get(i, (0, 0))[0] * (raw[i] or 0) for i in days)
                iv = sum(f.get(i, (0, 0))[1] * (raw[i] or 0) for i in days)
                o[f'foreign_net_{n_}d_pct'] = fv / tv if tv else None
                o[f'trust_net_{n_}d_pct'] = iv / tv if tv else None
                o[f'foreign_net_{n_}d_ntd_m'] = fv / 1e6
                o[f'trust_net_{n_}d_ntd_m'] = iv / 1e6
        pe, pb, yld = valu.get(code, (None, None, None))
        o['pe'], o['pb'], o['div_yield_pct'] = pe, pb, yld
        if code == '6669':
            s['notes'].append('PE from TWSE looks unadjusted for the 9/2 stock dividend (x2.98); comparable PE is roughly pe*2.98')
        if r['sector'] == '金融保險':
            s['notes'].append('monthly revenue of financials is not comparable (investment gains); excluded from revenue analysis')
        # data flags
        flags = list(s['notes'])
        rs = daily_rets(adj, i0, T)
        for i, x in rs.items():
            if abs(x) > 0.105 and not (code in LISTING and CAL[i] <= LISTING[code] + dt.timedelta(days=7)) \
                    and not (code == '3718' and CAL[i] <= D(2026, 9, 9)):
                flags.append(f'{CAL[i]} adj move {x:+.1%}')
        miss = [CAL[i] for i in range(max(B1Y, first) + 1, T + 1) if adj[i] is None]
        if miss:
            why = ' - no official trade: ' + ', '.join(NO_TRADE_CONFIRMED[code]) if code in NO_TRADE_CONFIRMED else ''
            flags.append(f'{len(miss)} non-trading days in 1y ({miss[0]}..{miss[-1]}){why}')
        if code in TRANSFER:
            flags = [f for f in flags if 'adj move' not in f] + [TRANSFER[code]]
        o['data_note'] = '; '.join(flags)
        rows.append(o)
        panel['stocks'][code] = {'adj': adj, 'raw': raw, 'val': val, 'rev': {f'{k[0]}-{k[1]}': v for k, v in rev.items()}}

    cols = list(rows[0].keys())
    for rr in rows:
        for k in rr:
            if k not in cols:
                cols.append(k)
    with open(os.path.join(BASE, 'perf_150.csv'), 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for rr in rows:
            w.writerow({k: (round(v, 6) if isinstance(v, float) else v) for k, v in rr.items()})
    json.dump(panel, open(os.path.join(OUT, 'panel.json'), 'w', encoding='utf-8'))
    json.dump({k: {kk: (vv.isoformat() if isinstance(vv, D) else vv) for kk, vv in v.items()} for k, v in idx_row.items()},
              open(os.path.join(OUT, 'index_metrics.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    print('rows', len(rows), 'cols', len(cols))
    print('bases: 1m', CAL[B1M], '3m', CAL[B3M], '6m', CAL[B6M], 'ytd', CAL[BYTD], '1y', CAL[B1Y], 'days in 1y', T - B1Y)
    for k, v in idx_row.items():
        print(k, {a: (round(b, 4) if isinstance(b, float) else b) for a, b in v.items()})


# Report grouping (this analysis only; not part of data/universe.csv). Broadly follows the
# sub-themes in docs/2026-10-22-agent-design.md §6.4 plus non-AI groups.
THEME_GROUPS = {
    '晶圓代工/封測': '2330 2303 5347 6770 3105 3711 6239 6147 3374 3264 2449',
    'IC設計/ASIC/IP': '2454 3443 3661 5274 3529 2379 3034 6415 4966 3227',
    '記憶體/儲存': '2408 2344 2337 8299 3260 2451 5289',
    'PCB/CCL/載板/材料': '2383 3037 8046 3189 6274 2368 3044 2313 4958 8358 1815 1802 1303',
    '半導體設備/測試介面/廠務': '7769 2360 6515 6223 6510 7734 6187 3131 7751 7828 3680 2404 6139 5536',
    '矽晶圓/半導體材料': '6488 5483 6182 4749 1785 4772 6548',
    '散熱': '3017 3653 3324',
    '電源/重電/電池': '2308 2301 1519 1504 6121 3211',
    'AI伺服器/ODM/PC/機構': '2317 2382 6669 3231 2356 2059 8210 6584 2357 2376 2377 4938 2324 2395',
    '網通/光通訊/連接': '2345 3081 3363 4979 3163 4991 3665 3533 6290 3491',
    '被動元件': '2327',
    '電子通路': '3702 3036 2347',
    '光學/面板/光電': '3008 2409 3481 6789 8069 3718',
    '金融': '2881 2882 2891 2885 2887 2886 2884 2880 2890 2892 5871 2834 2883 5880 2801 5876 2812 6023',
    '電信': '2412 3045 4904',
    '航運': '2603 2609 2615 2618 2610',
    '傳產/內需': '6505 1101 1216 1301 1326 2207 2002 1590 2912 1402 1605 5903 8415 8932 7750',
    '生技/遊戲': '6446 6919 4123 3293',
}
THEME = {c: g for g, cs in THEME_GROUPS.items() for c in cs.split()}

if __name__ == '__main__':
    assert len(THEME) == 150, len(THEME)
    main()
