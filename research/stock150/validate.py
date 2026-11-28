"""Validate Yahoo prices against official TWSE/TPEx daily data and build patches.csv.

1. Fetch official monthly daily-quote tables for the (market, code, month) pairs in CHECKS
   (TWSE afterTrading/STOCK_DAY, TPEx afterTrading/tradingStock) -> raw/official/.
2. Compare each official close with Yahoo's close (Yahoo's 'close' is split/stock-dividend
   adjusted, so it is multiplied back by the split factors that occur after the date).
3. Days where Yahoo shows a zero-volume flat bar but the official table shows trading are
   written to patches.csv (code,date,close,volume) and applied by compute_150.py.
4. Fetch the TAIEX total-return index (MFI94U) for the base months -> raw/official/.

Usage: python -I validate.py   (requests spaced >= 3 s)
"""
import csv, json, os, ssl, sys, time, urllib.request, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_yahoo, num, RAW, BASE

OFF = os.path.join(RAW, 'official')
os.makedirs(OFF, exist_ok=True)
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'
CTX = ssl.create_default_context()
CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT  # TWSE cert lacks SKI; chain/hostname still verified

CHECKS = [  # (market, code, yyyymm, why)
    ('twse', '2330', '202610', 'largest weight; last month'),
    ('twse', '1303', '202610', 'top 1y performer; last month'),
    ('twse', '6669', '202609', '9/2 stock split (1:2.98)'),
    ('twse', '2603', '202606', 'large cash dividend 6/17'),
    ('twse', '7769', '202511', 'Yahoo 11/27 move +10.9% > limit'),
    ('twse', '7769', '202512', 'first full month on TWSE after transfer from TPEx 11/27'),
    ('twse', '2884', '202511', 'Yahoo zero-volume flat bar 11/05'),
    ('twse', '2207', '202512', 'Yahoo zero-volume flat bar 12/18'),
    ('twse', '3665', '202606', 'Yahoo zero-volume flat bar 6/10'),
    ('tpex', '5274', '202610', 'TPEx #1; last month'),
    ('tpex', '4991', '202511', 'neighbouring month of the 4991 glitch'),
    ('tpex', '4991', '202512', 'Yahoo fractional prices before 12/22, +11.3% jump'),
    ('tpex', '7828', '202604', 'listing date (emerging board before)'),
    ('tpex', '3491', '202607', 'Yahoo zero-volume flat bar 7/15'),
    ('tpex', '8932', '202603', 'par-value split, suspension 2/25-3/6'),
    ('tpex', '3718', '202609', 'new holding company listed 9/3'),
]


def get(url):
    for k in range(4):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=40, context=CTX) as r:
                return r.read()
        except Exception as e:
            print('  retry', k, e)
            time.sleep(10 * (k + 1))
    raise RuntimeError(url)


def official(market, code, ym):
    fn = os.path.join(OFF, f'{market}_{code}_{ym}.json')
    if not os.path.exists(fn):
        if market == 'twse':
            url = f'https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date={ym}01&stockNo={code}&response=json'
        else:
            url = f'https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code={code}&date={ym[:4]}/{ym[4:]}/01&response=json'
        open(fn, 'wb').write(get(url))
        time.sleep(3.2)
    d = json.load(open(fn, encoding='utf-8'))
    rows = d['data'] if market == 'twse' else d['tables'][0]['data']
    out = {}
    for r in rows:
        y, m, dd = r[0].replace('*', '').split('/')
        day = dt.date(int(y) + 1911, int(m), int(dd))
        close = num(r[6])
        vol = num(r[1]) if market == 'twse' else (num(r[1]) or 0) * 1000  # TPEx: thousand shares
        if close is not None:
            out[day] = (close, vol)
    return out


def split_factor_after(s, day):
    f = 1.0
    for d, (a, b) in s['splits'].items():
        if d > day:
            f *= a / b
    return f


def main():
    patches, report = [], []
    for market, code, ym, why in CHECKS:
        off = official(market, code, ym)
        s = load_yahoo(code + ('.TW' if market == 'twse' else '.TWO'))
        y = {d: (c, v) for d, c, v in zip(s['dates'], s['close'], s['vol'])}
        n = mx = 0
        bad = []
        for day, (oc, ov) in sorted(off.items()):
            if day not in y:
                bad.append(f'{day} missing in Yahoo (official {oc})')
                continue
            yc, yv = y[day]
            yc_raw = yc * split_factor_after(s, day)
            diff = yc_raw / oc - 1
            n += 1
            mx = max(mx, abs(diff))
            if yv == 0 and ov:
                patches.append({'code': code, 'date': day.isoformat(), 'close': oc, 'volume': ov,
                                'source': f'{market} official {ym}'})
                bad.append(f'{day} Yahoo flat zero-volume bar {yc_raw:.2f}; official {oc} vol {ov:,.0f} -> patched')
            elif abs(diff) > 0.001:
                patches.append({'code': code, 'date': day.isoformat(), 'close': oc, 'volume': ov,
                                'source': f'{market} official {ym} (Yahoo close off by {diff:+.2%})'})
                bad.append(f'{day} Yahoo {yc_raw:.2f} vs official {oc} ({diff:+.2%}) -> patched')
        extra = [d for d in y if d.strftime('%Y%m') == ym and d not in off]
        if market == 'twse' and code == '7769' and ym == '202511':
            extra = []   # traded on TPEx until 11/26 (transfer listing); TWSE table starts 11/27
            bad.append('TPEx->TWSE transfer listing on 2025-11-27 (official row marked X = no price comparison); Yahoo pre-11/27 bars are TPEx trades')
        for d in extra:
            bad.append(f'{d} in Yahoo but not official (close {y[d][0]:.2f}, vol {y[d][1]})')
        report.append((market, code, ym, why, n, mx, bad))
    with open(os.path.join(BASE, 'patches.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['code', 'date', 'close', 'volume', 'source'])
        w.writeheader()
        w.writerows(patches)
    lines = []
    for market, code, ym, why, n, mx, bad in report:
        lines.append(f'{market} {code} {ym} ({why}): {n} days compared, max |diff| {mx:.3%}')
        lines += ['    ' + b for b in bad]
    # TAIEX total-return index for base months
    for ym in ('202510', '202512', '202610'):
        fn = os.path.join(OFF, f'MFI94U_{ym}.json')
        if not os.path.exists(fn):
            open(fn, 'wb').write(get(f'https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?date={ym}01&response=json'))
            time.sleep(3.2)
        d = json.load(open(fn, encoding='utf-8'))
        lines.append(f'MFI94U {ym}: ' + '; '.join(f'{r[0]}={r[1]}' for r in d.get('data', [])[-3:]))
    # TPEx index (cnyes OTC01) vs official TPEx monthly index table
    otc = json.load(open(os.path.join(RAW, 'cnyes', 'OTC01.json'), encoding='utf-8'))['data']
    cn = {dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=8))).date(): c for t, c in zip(otc['t'], otc['c'])}
    for ym in ('202510', '202603', '202607', '202610'):
        fn = os.path.join(OFF, f'tpex_index_{ym}.json')
        if not os.path.exists(fn):
            open(fn, 'wb').write(get(f'https://www.tpex.org.tw/www/zh-tw/indexInfo/inx?date={ym[:4]}/{ym[4:]}/01&response=json'))
            time.sleep(3.2)
        d = json.load(open(fn, encoding='utf-8'))
        n = mx = 0
        miss = []
        for r in d['tables'][0]['data']:
            day = dt.date(*map(int, r[0].split('/')))
            oc = num(r[4])
            if day not in cn:
                miss.append(str(day))
                continue
            n += 1
            mx = max(mx, abs(cn[day] / oc - 1))
        lines.append(f'TPEx index {ym}: {n} days vs cnyes OTC01, max |diff| {mx:.4%}' + (f'; missing in cnyes {miss}' if miss else ''))
    txt = '\n'.join(lines)
    open(os.path.join(BASE, 'out', 'validation_official.txt'), 'w', encoding='utf-8').write(txt)
    print(txt)


if __name__ == '__main__':
    os.makedirs(os.path.join(BASE, 'out'), exist_ok=True)
    main()
