"""Shared loaders for the stock150 scripts (stdlib only).

Series layout: dict with keys dates (list[date], ascending), open, high, low, close, adj, vol,
plus 'divs' {date: amount} and 'splits' {date: ratio}. Days where Yahoo returns null close are dropped.
"""
import csv, json, os, datetime as dt

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(BASE, '..', '..'))
RAW = os.path.join(BASE, 'raw')
TZ = dt.timezone(dt.timedelta(hours=8))
END = dt.date(2026, 10, 22)


def load_universe():
    return list(csv.DictReader(open(os.path.join(ROOT, 'data', 'universe.csv'), encoding='utf-8-sig')))


def ysym(r):
    return r['code'] + ('.TW' if r['market'] == 'twse' else '.TWO')


def load_yahoo(symbol):
    fn = os.path.join(RAW, 'yahoo', symbol.replace('^', '_') + '.json')
    d = json.load(open(fn, encoding='utf-8'))['chart']['result'][0]
    ts = d.get('timestamp') or []
    q = d['indicators']['quote'][0]
    adj = d['indicators'].get('adjclose', [{}])[0].get('adjclose') or q['close']
    out = {k: [] for k in ('dates', 'open', 'high', 'low', 'close', 'adj', 'vol')}
    seen = set()
    for i, t in enumerate(ts):
        c = q['close'][i]
        if c is None or adj[i] is None:
            continue
        day = dt.datetime.fromtimestamp(t, TZ).date()
        if day > END or day in seen:
            continue
        seen.add(day)
        out['dates'].append(day)
        out['open'].append(q['open'][i])
        out['high'].append(q['high'][i])
        out['low'].append(q['low'][i])
        out['close'].append(c)
        out['adj'].append(adj[i])
        out['vol'].append(q['volume'][i] or 0)
    ev = d.get('events', {})
    out['divs'] = {dt.datetime.fromtimestamp(int(k), TZ).date(): v['amount'] for k, v in ev.get('dividends', {}).items()}
    out['splits'] = {dt.datetime.fromtimestamp(int(k), TZ).date(): (v['numerator'], v['denominator'])
                     for k, v in ev.get('splits', {}).items()}
    out['meta'] = d['meta']
    return out


def load_cnyes(name):
    fn = os.path.join(RAW, 'cnyes', name + '.json')
    d = json.load(open(fn, encoding='utf-8'))['data']
    rows = sorted(zip(d['t'], d['c']))
    out = {'dates': [], 'close': []}
    for t, c in rows:
        day = dt.datetime.fromtimestamp(t, TZ).date()
        if day > END or c is None:
            continue
        out['dates'].append(day)
        out['close'].append(c)
    out['adj'] = out['close']
    return out


def num(s):
    s = str(s).replace(',', '').strip()
    try:
        return float(s)
    except ValueError:
        return None
