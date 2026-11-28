"""Fetch monthly revenue (2024-01 .. latest) for the 150 stocks from FinMind (no token).

FinMind free tier without token allows roughly 300 requests/hour, so requests are spaced
~12.5 s apart. Cached per stock under raw/finmind_rev/{code}.json; re-runs skip cached files.

Note on FinMind fields: `date` is the first day of the month AFTER the revenue month
(e.g. date=2026-10-01 holds September 2026 revenue); `create_time` is when FinMind recorded it,
close to the public announcement date (legal deadline: the 10th of the following month).

Usage: python -I fetch_revenue.py [--force] [--sleep 12.5]
"""
import csv, json, os, sys, time, urllib.request, urllib.error

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(BASE, '..', '..'))
RAW = os.path.join(BASE, 'raw', 'finmind_rev')
os.makedirs(RAW, exist_ok=True)
FORCE = '--force' in sys.argv
SLEEP = float(sys.argv[sys.argv.index('--sleep') + 1]) if '--sleep' in sys.argv else 12.5


def get(url, tries=6):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            body = e.read()[:300]
            print('  HTTP', e.code, body, flush=True)
            time.sleep(60 * (k + 1) if e.code in (402, 429) else 10)
        except Exception as e:
            print('  err', e, flush=True)
            time.sleep(10 * (k + 1))
    raise RuntimeError('failed ' + url)


def main():
    uni = list(csv.DictReader(open(os.path.join(ROOT, 'data', 'universe.csv'), encoding='utf-8-sig')))
    # 5371 中光電 = predecessor of 3718 中光電投控 (1:1 share swap 2026-09-03); its history is spliced in compute_150.py
    for code in [r['code'] for r in uni] + ['5371']:
        fn = os.path.join(RAW, code + '.json')
        if os.path.exists(fn) and not FORCE:
            continue
        url = ('https://api.finmindtrade.com/api/v4/data?dataset=TaiwanStockMonthRevenue'
               f'&data_id={code}&start_date=2024-01-01')
        body = get(url)
        d = json.loads(body)
        if d.get('status') != 200:
            print(code, 'status', d.get('status'), d.get('msg'), flush=True)
            time.sleep(120)
            continue
        with open(fn, 'wb') as f:
            f.write(body)
        print(code, len(d['data']), 'rows', flush=True)
        time.sleep(SLEEP)


if __name__ == '__main__':
    main()
