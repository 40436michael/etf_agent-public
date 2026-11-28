"""Fetch daily OHLCV for the 150-stock universe from Yahoo, 2023-01-01 .. 2026-11-03.

Kronos needs open/high/low/close/volume and a 512-bar lookback, so the first forecast
(2025-11-03) needs bars back to about 2023-09. Raw JSON is cached under raw/yahoo/;
re-running skips cached files unless --force.  Output: raw/ohlcv.csv (gitignored), one row per
(code, date), with columns code,date,open,high,low,close,volume,amount.

Prices are raw (not adjusted).  Kronos is fed raw bars, as a chart reader would see them;
returns for scoring are taken from these raw closes too, except across ex-dividend days,
where the adj factor (adjclose/close) is used, see evaluate.py.

Usage: python -I fetch_ohlcv.py [--force]
"""
import csv, json, os, sys, time, urllib.request, urllib.error, datetime as dt

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(BASE, '..', '..'))
RAW = os.path.join(BASE, 'raw', 'yahoo')
OUT = os.path.join(BASE, 'out')
os.makedirs(RAW, exist_ok=True)
os.makedirs(OUT, exist_ok=True)
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'
FORCE = '--force' in sys.argv
TZ = dt.timezone(dt.timedelta(hours=8))
P1 = int(dt.datetime(2023, 1, 1, tzinfo=TZ).timestamp())
P2 = int(dt.datetime(2026, 11, 3, 23, 59, tzinfo=TZ).timestamp())


def get(url, tries=5):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(5 * (k + 1))
                continue
            raise
        except Exception:
            time.sleep(3 * (k + 1))
    raise RuntimeError('failed: ' + url)


def fetch(symbol):
    fn = os.path.join(RAW, symbol.replace('^', '_') + '.json')
    if not os.path.exists(fn) or FORCE:
        url = ('https://query1.finance.yahoo.com/v8/finance/chart/' + urllib.request.quote(symbol)
               + f'?period1={P1}&period2={P2}&interval=1d&events=div%2Csplit&includeAdjustedClose=true')
        body = get(url)
        with open(fn, 'wb') as f:
            f.write(body)
        time.sleep(0.6)
    with open(fn, 'rb') as f:
        return json.load(f)


def main():
    with open(os.path.join(ROOT, 'data', 'universe.csv'), encoding='utf-8') as f:
        uni = list(csv.DictReader(f))
    rows, bad = [], []
    for u in uni:
        code = u['code']
        sym = code + ('.TW' if u['market'] == 'twse' else '.TWO')
        d = fetch(sym)
        res = (d.get('chart') or {}).get('result')
        if not res or not res[0].get('timestamp'):
            bad.append(sym)
            continue
        r = res[0]
        q = r['indicators']['quote'][0]
        adj = (r['indicators'].get('adjclose') or [{}])[0].get('adjclose') or [None] * len(r['timestamp'])
        for i, ts in enumerate(r['timestamp']):
            o, h, l, c, v = q['open'][i], q['high'][i], q['low'][i], q['close'][i], q['volume'][i]
            if None in (o, h, l, c) or v is None or c <= 0:
                continue
            day = dt.datetime.fromtimestamp(ts, TZ).date().isoformat()
            rows.append((code, day, o, h, l, c, v, c * v, adj[i] if adj[i] is not None else c))
        print(sym, len(r['timestamp']), flush=True)
    with open(os.path.join(BASE, 'raw', 'ohlcv.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['code', 'date', 'open', 'high', 'low', 'close', 'volume', 'amount', 'adjclose'])
        w.writerows(rows)
    print('rows', len(rows), 'bad', bad)


if __name__ == '__main__':
    main()
