"""Rolling Kronos-base forecasts for the 150-stock universe.

For every forecast origin t (a trading day whose close is the last bar Kronos sees), feed the
last 512 daily OHLCV bars of each stock and forecast the next H bars.  Origins run from the
last trading day before --start to the day before --end, so the 1-day targets fall in
[--start, --end].  Stocks with fewer than 512 bars at t run in a second batch whose context is
the shortest such history (>= --min-ctx bars); shorter ones are skipped.

Output (resumable; finished origins are skipped): raw/preds_<tag>.csv
  origin, code, ctx, h, target, p_open, p_high, p_low, p_close, p_volume, last_close

Usage (Kronos venv):
  python run_kronos.py --repo C:/etf_agent_data/work/kronos/repo --samples 5 --pred-len 5
  python run_kronos.py ... --bench            # time one origin and exit
"""
import argparse, csv, os, sys, time

import numpy as np
import pandas as pd
import torch

BASE = os.path.dirname(os.path.abspath(__file__))


def load_bars():
    d = pd.read_csv(os.path.join(BASE, 'raw', 'ohlcv.csv'), dtype={'code': str})
    d['date'] = pd.to_datetime(d['date'])
    return {c: g.sort_values('date').reset_index(drop=True) for c, g in d.groupby('code')}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', required=True)
    ap.add_argument('--model', default='NeoQuasar/Kronos-base')
    ap.add_argument('--tokenizer', default='NeoQuasar/Kronos-Tokenizer-base')
    ap.add_argument('--ctx', type=int, default=512)
    ap.add_argument('--min-ctx', type=int, default=100)
    ap.add_argument('--pred-len', type=int, default=5)
    ap.add_argument('--samples', type=int, default=5)
    ap.add_argument('--T', type=float, default=1.0)
    ap.add_argument('--top-p', type=float, default=0.9)
    ap.add_argument('--chunk', type=int, default=150, help='series per GPU batch (before x samples)')
    ap.add_argument('--start', default='2025-11-01')
    ap.add_argument('--end', default='2026-10-31')
    ap.add_argument('--tag', default=None, help='default ctx<ctx>_t<HHMM>')
    ap.add_argument('--stamp', default='15:00',
                    help='time of day stamped on every daily bar; Kronos-base reads hour/minute, '
                         'and 00:00 stamps make it forecast crashes for stocks that ran up')
    ap.add_argument('--bench', action='store_true')
    a = ap.parse_args()
    off = pd.Timedelta(hours=int(a.stamp[:2]), minutes=int(a.stamp[3:]))
    a.tag = a.tag or f'ctx{a.ctx}_t{a.stamp.replace(":", "")}'

    sys.path.insert(0, a.repo)
    from model import Kronos, KronosTokenizer, KronosPredictor

    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    tok = KronosTokenizer.from_pretrained(a.tokenizer)
    mdl = Kronos.from_pretrained(a.model)
    tok.eval(); mdl.eval()
    pred = KronosPredictor(mdl, tok, device='cuda:0', max_context=a.ctx)

    bars = load_bars()
    cal = sorted(set(pd.concat([g['date'] for g in bars.values()])))
    start, end = pd.Timestamp(a.start), pd.Timestamp(a.end)
    first = max(i for i, d in enumerate(cal) if d < start)
    last = max(i for i, d in enumerate(cal) if d < end)    # last origin: day before --end
    origins = cal[first:last + 1]

    out = os.path.join(BASE, 'raw', f'preds_{a.tag}.csv')
    done = set()
    if os.path.exists(out) and not a.bench:
        done = set(pd.read_csv(out, usecols=['origin'])['origin'].unique())
    f = None
    if not a.bench:
        new = not os.path.exists(out)
        f = open(out, 'a', newline='', encoding='utf-8')
        w = csv.writer(f, lineterminator='\n')
        if new:
            w.writerow(['origin', 'code', 'ctx', 'h', 'target', 'p_open', 'p_high', 'p_low',
                        'p_close', 'p_volume', 'last_close'])

    cols = ['open', 'high', 'low', 'close', 'volume', 'amount']
    t0 = time.time()
    for k, t in enumerate(origins):
        tkey = t.date().isoformat()
        if tkey in done:
            continue
        oi = cal.index(t)
        fut = cal[oi + 1: oi + 1 + a.pred_len]
        if len(fut) < a.pred_len:      # pad future stamps with weekdays past the data end
            extra = pd.bdate_range(cal[-1] + pd.Timedelta(days=1), periods=a.pred_len - len(fut))
            fut = list(fut) + list(extra)
        y_ts = pd.Series(pd.DatetimeIndex(fut)) + off
        full, short = [], []
        for c, g in bars.items():
            h = g[g['date'] <= t]
            if len(h) == 0 or h['date'].iloc[-1] != t:   # not traded at t (suspended / unlisted)
                continue
            (full if len(h) >= a.ctx else short).append((c, h))
        groups = [(a.ctx, full)]
        short = [(c, h) for c, h in short if len(h) >= a.min_ctx]
        if short:
            groups.append((min(len(h) for _, h in short), short))
        torch.manual_seed(oi)
        np.random.seed(oi)
        rows = []
        for n, items in groups:
            for s in range(0, len(items), a.chunk):
                part = items[s:s + a.chunk]
                dfs = [h.iloc[-n:][cols].reset_index(drop=True) for _, h in part]
                xts = [h.iloc[-n:]['date'].reset_index(drop=True) + off for _, h in part]
                res = pred.predict_batch(dfs, xts, [y_ts] * len(part), pred_len=a.pred_len,
                                         T=a.T, top_k=0, top_p=a.top_p,
                                         sample_count=a.samples, verbose=False)
                for (c, h), r in zip(part, res):
                    lc = float(h['close'].iloc[-1])
                    for j in range(a.pred_len):
                        rows.append([tkey, c, n, j + 1, fut[j].date().isoformat(),
                                     *[round(float(r.iloc[j][x]), 4) for x in ('open', 'high', 'low', 'close', 'volume')], lc])
        if a.bench:
            print(f'origin {tkey}: {len(full)} full + {len(short)} short series, '
                  f'{time.time() - t0:.1f}s, peak mem {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB')
            print(pd.DataFrame(rows[:10]))
            return
        w.writerows(rows)
        f.flush()
        el = time.time() - t0
        print(f'[{k + 1}/{len(origins)}] {tkey} n={len(full)}+{len(short)} {el / 60:.1f} min', flush=True)
    if f:
        f.close()


if __name__ == '__main__':
    main()
