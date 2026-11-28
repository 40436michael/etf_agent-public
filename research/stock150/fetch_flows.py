"""Fetch whole-market institutional net buy (per trading date) and PE/PB/yield (latest date).

  TWSE  fund/T86 (selectType=ALLBUT0999)       -> raw/flows/twse_YYYYMMDD.json   (unit: shares)
  TPEx  insti/dailyTrade (type=Daily, sect=EW) -> raw/flows/tpex_YYYYMMDD.json   (unit: shares)
  TWSE  afterTrading/BWIBBU_d                  -> raw/val/twse_YYYYMMDD.json
  TPEx  afterTrading/peQryDate                 -> raw/val/tpex_YYYYMMDD.json

Trading dates come from the cached cnyes TSE01 series (run fetch_prices.py first).
Requests are spaced >= 3 s apart (TWSE throttles aggressive clients).

Usage: python -I fetch_flows.py [--days 65]
"""
import json, os, ssl, sys, time, urllib.request, datetime as dt

BASE = os.path.dirname(os.path.abspath(__file__))
RAW_F = os.path.join(BASE, 'raw', 'flows')
RAW_V = os.path.join(BASE, 'raw', 'val')
os.makedirs(RAW_F, exist_ok=True)
os.makedirs(RAW_V, exist_ok=True)
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'
DAYS = int(sys.argv[sys.argv.index('--days') + 1]) if '--days' in sys.argv else 65
TZ = dt.timezone(dt.timedelta(hours=8))
# TWSE's certificate lacks a Subject Key Identifier, which Python 3.13+ rejects under
# VERIFY_X509_STRICT. Keep normal chain/hostname verification, drop only the strict flag.
CTX = ssl.create_default_context()
CTX.verify_flags &= ~ssl.VERIFY_X509_STRICT


def get(url, tries=4):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=40, context=CTX) as r:
                return r.read()
        except Exception as e:
            print('  retry', k, e, flush=True)
            time.sleep(15 * (k + 1))
    raise RuntimeError(url)


def ok_twse(b):
    try:
        return json.loads(b).get('stat') == 'OK'
    except Exception:
        return False


def ok_tpex(b):
    try:
        d = json.loads(b)
        return bool(d.get('tables')) and len(d['tables'][0].get('data', [])) > 100
    except Exception:
        return False


def fetch(fn, url, check):
    if os.path.exists(fn):
        return 'cached'
    b = get(url)
    time.sleep(3.2)
    if not check(b):
        return 'BAD ' + b[:150].decode('utf-8', 'replace')
    open(fn, 'wb').write(b)
    return 'ok'


def main():
    # Calendar from cnyes TSE01 (Yahoo ^TWII lacks the last two sessions, 10/21-10/22).
    y = json.load(open(os.path.join(BASE, 'raw', 'cnyes', 'TSE01.json'), encoding='utf-8'))
    ts = y['data']['t']
    dates = sorted({dt.datetime.fromtimestamp(t, TZ).date() for t in ts})
    dates = [d for d in dates if d <= dt.date(2026, 10, 22)][-DAYS:]
    last = dates[-1]
    print('val', fetch(os.path.join(RAW_V, f'twse_{last:%Y%m%d}.json'),
                       f'https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date={last:%Y%m%d}&selectType=ALL&response=json', ok_twse))
    print('val', fetch(os.path.join(RAW_V, f'tpex_{last:%Y%m%d}.json'),
                       f'https://www.tpex.org.tw/www/zh-tw/afterTrading/peQryDate?date={last:%Y/%m/%d}&response=json', ok_tpex))
    for d in reversed(dates):
        a = fetch(os.path.join(RAW_F, f'twse_{d:%Y%m%d}.json'),
                  f'https://www.twse.com.tw/rwd/zh/fund/T86?date={d:%Y%m%d}&selectType=ALLBUT0999&response=json', ok_twse)
        b = fetch(os.path.join(RAW_F, f'tpex_{d:%Y%m%d}.json'),
                  f'https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={d:%Y/%m/%d}&response=json', ok_tpex)
        print(d, a, b, flush=True)


if __name__ == '__main__':
    main()
