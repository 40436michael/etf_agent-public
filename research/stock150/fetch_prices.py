"""Fetch ~2 years of daily OHLCV + adjclose for the 150-stock universe and indices.

Sources
  - Yahoo chart API  : 150 stocks ({code}.TW / {code}.TWO) and ^TWII (TAIEX)
  - cnyes charting API: TWS:OTC01:INDEX (TPEx index; Yahoo has no TPEx index symbol)
                        TWS:TSE01:INDEX (TAIEX, used only to cross-check Yahoo)
Raw responses are cached as JSON under raw/yahoo/ and raw/cnyes/; re-running skips cached files
unless --force is given.

Usage: python -I fetch_prices.py [--force]
"""
import csv, json, os, sys, time, urllib.request, urllib.error, datetime as dt

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(BASE, '..', '..'))
RAW_Y = os.path.join(BASE, 'raw', 'yahoo')
RAW_C = os.path.join(BASE, 'raw', 'cnyes')
os.makedirs(RAW_Y, exist_ok=True)
os.makedirs(RAW_C, exist_ok=True)
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'
FORCE = '--force' in sys.argv

TZ = dt.timezone(dt.timedelta(hours=8))
P1 = int(dt.datetime(2024, 9, 1, tzinfo=TZ).timestamp())
P2 = int(dt.datetime(2026, 10, 23, 23, 59, tzinfo=TZ).timestamp())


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


def yahoo(symbol):
    fn = os.path.join(RAW_Y, symbol.replace('^', '_') + '.json')
    if os.path.exists(fn) and not FORCE:
        return 'cached'
    url = ('https://query1.finance.yahoo.com/v8/finance/chart/' + urllib.request.quote(symbol)
           + f'?period1={P1}&period2={P2}&interval=1d&events=div%2Csplit&includeAdjustedClose=true')
    body = get(url)
    d = json.loads(body)
    if not d.get('chart', {}).get('result'):
        return 'empty: ' + body[:200].decode('utf-8', 'replace')
    with open(fn, 'wb') as f:
        f.write(body)
    return 'ok %d bars' % len(d['chart']['result'][0].get('timestamp') or [])


def cnyes(sym, name):
    fn = os.path.join(RAW_C, name + '.json')
    if os.path.exists(fn) and not FORCE:
        return 'cached'
    url = f'https://ws.api.cnyes.com/ws/api/v1/charting/history?resolution=D&symbol={sym}&from={P2}&to={P1}'
    body = get(url)
    d = json.loads(body)
    with open(fn, 'wb') as f:
        f.write(body)
    return 'ok %d bars' % len(d['data']['t'])


def main():
    uni = list(csv.DictReader(open(os.path.join(ROOT, 'data', 'universe.csv'), encoding='utf-8-sig')))
    print('^TWII', yahoo('^TWII'))
    print('OTC01', cnyes('TWS:OTC01:INDEX', 'OTC01'))
    print('TSE01', cnyes('TWS:TSE01:INDEX', 'TSE01'))
    # 3718 中光電投控 listed 2026-09-03 via share swap from 5371 中光電 (delisted 2026-08-21);
    # Yahoo dropped 5371's history, so take it from cnyes (raw, not dividend-adjusted).
    print('5371', cnyes('TWS:5371:STOCK', '5371'))
    for r in uni:
        sym = r['code'] + ('.TW' if r['market'] == 'twse' else '.TWO')
        res = yahoo(sym)
        print(sym, res, flush=True)
        if res != 'cached':
            time.sleep(0.8)


if __name__ == '__main__':
    main()
