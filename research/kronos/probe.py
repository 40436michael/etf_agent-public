"""Probe why Kronos forecasts huge drops for stocks that ran up: tokenizer round trip and
input variants on a few stocks at one origin.  Usage: python probe.py --repo <Kronos repo>"""
import argparse, os, sys

import numpy as np
import pandas as pd
import torch

BASE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument('--repo', required=True)
ap.add_argument('--origin', default='2025-10-31')
ap.add_argument('--codes', default='2383,6515,2308,2330,1216,2881')
a = ap.parse_args()
sys.path.insert(0, a.repo)
from model import Kronos, KronosTokenizer, KronosPredictor

tok = KronosTokenizer.from_pretrained('NeoQuasar/Kronos-Tokenizer-base').eval()
mdl = Kronos.from_pretrained('NeoQuasar/Kronos-base').eval()
P = KronosPredictor(mdl, tok, device='cuda:0', max_context=512)
d = pd.read_csv(os.path.join(BASE, 'raw', 'ohlcv.csv'), dtype={'code': str})
d['date'] = pd.to_datetime(d['date'])
cols = ['open', 'high', 'low', 'close', 'volume', 'amount']
t = pd.Timestamp(a.origin)
cal = sorted(d['date'].unique())
fut = pd.Series(pd.DatetimeIndex(cal[cal.index(t) + 1: cal.index(t) + 6]))


def roundtrip(x):
    """normalised tokenizer reconstruction error of the last 5 bars (close column)."""
    m, s = x.mean(0), x.std(0)
    z = np.clip((x - m) / (s + 1e-5), -5, 5)
    zt = torch.from_numpy(z[None].astype(np.float32)).cuda()
    with torch.no_grad():
        idx = tok.encode(zt, half=True)
        rec = tok.decode(idx, half=True).cpu().numpy()[0]
    return (rec[-5:, 3] * (s[3] + 1e-5) + m[3]), z[-5:, 3]


for c in a.codes.split(','):
    g = d[(d['code'] == c) & (d['date'] <= t)].tail(512).reset_index(drop=True)
    x = g[cols].values.astype(np.float64)
    rec, zl = roundtrip(x)
    print(f'\n{c} last closes {np.round(x[-5:, 3], 1)}  z {np.round(zl, 2)}')
    print(f'   tokenizer round trip of last 5 closes: {np.round(rec, 1)}')
    lc = x[-1, 3]
    variants = {}
    for n in (512, 256, 128, 64):
        variants[f'raw ctx{n}'] = (g.iloc[-n:][cols].reset_index(drop=True), g.iloc[-n:]['date'].reset_index(drop=True), False)
    lg = g.copy()
    lg[['open', 'high', 'low', 'close']] = np.log(lg[['open', 'high', 'low', 'close']])
    lg[['volume', 'amount']] = np.log1p(lg[['volume', 'amount']])
    variants['log ctx512'] = (lg[cols], g['date'], True)
    for name, (df, xt, islog) in variants.items():
        torch.manual_seed(0)
        r = P.predict(df, xt, fut, pred_len=5, T=1.0, top_p=0.9, sample_count=5, verbose=False)
        pc = np.exp(r['close'].values) if islog else r['close'].values
        print(f'   {name:11s} forecast closes {np.round(pc, 1)}  h1 {pc[0] / lc - 1:+.1%}  h5 {pc[4] / lc - 1:+.1%}')
