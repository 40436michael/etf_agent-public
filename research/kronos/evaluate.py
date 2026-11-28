"""Score Kronos rolling forecasts against what happened.

Reads raw/ohlcv.csv and raw/preds_<tag>.csv; writes out/kronos_eval_<tag>.md and out/*.png.

Returns are total returns from Yahoo adjclose (ex-dividend drops do not count as misses);
price errors use raw closes, which is what Kronos was fed.

Metrics, for each horizon h (trading days after the origin):
  price      MAPE of the forecast close vs the actual close, against the random walk
             (forecast = last close); ratio < 1 means Kronos beats "nothing moves".
  direction  share of (stock, origin) pairs where the forecast and actual returns share a sign.
  rank IC    Spearman, across stocks, of forecast return vs actual return, per origin.
             t-stat for h > 1 uses non-overlapping origins (every h-th one).
  top 20     equal-weight 20 names with the highest forecast return, held h days, minus the
             equal-weight universe; net of 0.585% round trip on names that change.
  range      Spearman of forecast (high-low)/last close vs actual, against the trailing 20-day
             average range (a volatility forecast with no model).
Baselines on the same pairs: 5-day reversal, 20-day momentum.

Usage (Kronos venv): python evaluate.py [--tag base]
"""
import argparse, os

import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, 'out')
COST = 0.00585          # buy 0.1425% + sell 0.1425% + tax 0.3%
TOPK = 20


def tstat(x):
    x = pd.Series(x).dropna()
    return x.mean() / x.std(ddof=1) * np.sqrt(len(x)) if len(x) > 2 else np.nan


def xs_spearman(df, a, b):
    def one(g):
        g = g[[a, b]].dropna()
        return g[a].rank().corr(g[b].rank()) if len(g) >= 20 else np.nan
    return df.groupby('origin')[[a, b]].apply(one)


def load(tag):
    bars = pd.read_csv(os.path.join(BASE, 'raw', 'ohlcv.csv'), dtype={'code': str})
    bars = bars.sort_values(['code', 'date'])
    g = bars.groupby('code')
    bars['rng'] = (bars['high'] - bars['low']) / g['close'].shift(1)
    bars['rng20'] = g['rng'].transform(lambda s: s.rolling(20).mean())
    bars['ret5'] = g['adjclose'].pct_change(5)
    bars['ret20'] = g['adjclose'].pct_change(20)
    p = pd.read_csv(os.path.join(BASE, 'raw', f'preds_{tag}.csv'), dtype={'code': str})
    o = bars[['code', 'date', 'adjclose', 'close', 'rng20', 'ret5', 'ret20']].rename(
        columns={'date': 'origin', 'adjclose': 'adj0', 'close': 'close0'})
    t = bars[['code', 'date', 'adjclose', 'close', 'high', 'low', 'open']].rename(
        columns={'date': 'target', 'adjclose': 'adj1', 'close': 'a_close', 'high': 'a_high',
                 'low': 'a_low', 'open': 'a_open'})
    d = p.merge(o, on=['code', 'origin'], how='left').merge(t, on=['code', 'target'], how='inner')
    d['pr'] = d['p_close'] / d['last_close'] - 1
    d['ar'] = d['adj1'] / d['adj0'] - 1
    d['p_rng'] = (d['p_high'] - d['p_low']) / d['last_close']
    d['a_rng'] = (d['a_high'] - d['a_low']) / d['last_close']
    d['rev5'] = -d['ret5']
    return d


def topk_series(dh, h):
    """Top-K by forecast, rebalanced every h origins (non-overlapping holding periods)."""
    origins = sorted(dh['origin'].unique())[::h]
    prev, rows = set(), []
    for o in origins:
        g = dh[dh['origin'] == o].dropna(subset=['pr', 'ar'])
        if len(g) < 50:
            continue
        top = g.nlargest(TOPK, 'pr')
        bot = g.nsmallest(TOPK, 'pr')
        names = set(top['code'])
        turn = len(names - prev) / TOPK if prev else 1.0
        prev = names
        rows.append(dict(origin=o, top=top['ar'].mean(), bot=bot['ar'].mean(), ew=g['ar'].mean(),
                         turn=turn))
    r = pd.DataFrame(rows).set_index('origin')
    r['ex'] = r['top'] - r['ew']
    r['ex_net'] = r['ex'] - r['turn'] * COST
    return r


def fmt(x, pct=False, d=3):
    if pd.isna(x):
        return '–'
    return f'{x * 100:+.2f}%' if pct else f'{x:+.{d}f}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', default='base')
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    d = load(a.tag)
    H = sorted(d['h'].unique())
    n_orig = d['origin'].nunique()
    L = [f'# Kronos-base 回測：150 檔，{d["origin"].min()} → {d["target"].max()}', '',
         f'預測起點 {n_orig} 個交易日、每天 {d.groupby("origin")["code"].nunique().median():.0f} 檔、'
         f'每次往後 {max(H)} 根日 K；設定 `{a.tag}`（context 長度與日 K 時間戳記），5 條取樣路徑平均。', '']

    # 1. price error vs random walk
    L += ['## 1. 收盤價誤差（對「價格不動」的隨機漫步）', '',
          '| h | Kronos MAPE | 隨機漫步 MAPE | 比值 | 方向命中率 | 實際上漲比例 | 預測上漲比例 |',
          '|---|---|---|---|---|---|---|']
    for h in H:
        x = d[d['h'] == h]
        mk = (x['p_close'] / x['a_close'] - 1).abs().mean()
        mr = (x['last_close'] / x['a_close'] - 1).abs().mean()
        nz = x[x['ar'] != 0]
        hit = (np.sign(nz['pr']) == np.sign(nz['ar'])).mean()
        L.append(f'| {h} | {mk * 100:.2f}% | {mr * 100:.2f}% | {mk / mr:.3f} | {hit * 100:.1f}% | '
                 f'{(nz["ar"] > 0).mean() * 100:.1f}% | {(nz["pr"] > 0).mean() * 100:.1f}% |')

    # 2. rank IC
    L += ['', '## 2. 橫斷面 Rank IC（每天 150 檔排名 vs 實際報酬排名）', '',
          '| h | 訊號 | 平均 IC | IC>0 天數比 | ICIR | t 值（不重疊） |', '|---|---|---|---|---|---|']
    ics = {}
    for h in H:
        x = d[d['h'] == h]
        for name, col in (('Kronos', 'pr'), ('5 日反轉', 'rev5'), ('20 日動能', 'ret20')):
            ic = xs_spearman(x, col, 'ar').dropna()
            ics[(h, name)] = ic
            ic_no = ic.iloc[::h]
            L.append(f'| {h} | {name} | {fmt(ic.mean())} | {(ic > 0).mean() * 100:.0f}% | '
                     f'{ic.mean() / ic.std():+.2f} | {tstat(ic_no):+.2f} |')
    # partial: Kronos after removing reversal (is it just a reversal signal?)
    L += ['', 'Kronos 預測和反轉／動能訊號的橫斷面相關（平均 Spearman，h=1）：']
    x1 = d[d['h'] == 1]
    L.append(f'- 對 5 日反轉 {fmt(xs_spearman(x1, "pr", "rev5").mean())}，'
             f'對 20 日動能 {fmt(xs_spearman(x1, "pr", "ret20").mean())}')

    # 3. monthly IC for h=1 and h=5
    L += ['', '## 3. 每月平均 Rank IC', '', '| 月份 | h=1 | h=5 | 5 日反轉 h=1 |', '|---|---|---|---|']
    m1 = ics[(1, 'Kronos')].groupby(lambda s: s[:7]).mean()
    m5 = ics[(max(H), 'Kronos')].groupby(lambda s: s[:7]).mean()
    mr = ics[(1, '5 日反轉')].groupby(lambda s: s[:7]).mean()
    for m in m1.index:
        L.append(f'| {m} | {fmt(m1.get(m))} | {fmt(m5.get(m))} | {fmt(mr.get(m))} |')

    # 4. top-20 portfolio
    L += ['', f'## 4. 選股：預測報酬前 {TOPK} 名等權，持有 h 天後換股', '',
          '| h | 期數 | 前20 平均報酬/期 | 後20 | 150 檔等權 | 超額/期 | 換手率 | 扣成本超額/期 | 累積超額（扣成本） | 超額>0 期數比 |',
          '|---|---|---|---|---|---|---|---|---|---|']
    curves = {}
    for h in (1, max(H)):
        r = topk_series(d[d['h'] == h], h)
        curves[h] = r
        cum = (1 + r['ex_net']).prod() - 1
        L.append(f'| {h} | {len(r)} | {fmt(r["top"].mean(), True)} | {fmt(r["bot"].mean(), True)} | '
                 f'{fmt(r["ew"].mean(), True)} | {fmt(r["ex"].mean(), True)} | {r["turn"].mean() * 100:.0f}% | '
                 f'{fmt(r["ex_net"].mean(), True)} | {fmt(cum, True)} | {(r["ex"] > 0).mean() * 100:.0f}% |')

    # 5. candle range (volatility) forecast
    L += ['', '## 5. K 棒振幅（高-低）預測', '',
          '| h | Kronos 振幅 IC | 20 日均振幅 IC | Kronos 預測振幅中位數 | 實際振幅中位數 |', '|---|---|---|---|---|']
    for h in H:
        x = d[d['h'] == h]
        L.append(f'| {h} | {fmt(xs_spearman(x, "p_rng", "a_rng").mean())} | '
                 f'{fmt(xs_spearman(x, "rng20", "a_rng").mean())} | {x["p_rng"].median() * 100:.2f}% | '
                 f'{x["a_rng"].median() * 100:.2f}% |')

    # 6. calibration
    L += ['', '## 6. 預測幅度校準（h=1 / h=5）', '']
    for h in (1, max(H)):
        x = d[d['h'] == h].dropna(subset=['pr', 'ar'])
        beta = np.polyfit(x['pr'], x['ar'], 1)[0]
        L.append(f'- h={h}：預測報酬平均 {fmt(x["pr"].mean(), True)}、實際 {fmt(x["ar"].mean(), True)}；'
                 f'|預測| 中位數 {x["pr"].abs().median() * 100:.2f}%、|實際| {x["ar"].abs().median() * 100:.2f}%；'
                 f'實際對預測迴歸斜率 {beta:+.3f}、合併相關 {x["pr"].corr(x["ar"]):+.3f}')
    # deciles of forecast vs realized
    x = d[d['h'] == 1].dropna(subset=['pr', 'ar']).copy()
    x['dec'] = x.groupby('origin')['pr'].transform(lambda s: pd.qcut(s.rank(method='first'), 10, labels=False))
    dec = x.groupby('dec')[['pr', 'ar']].mean()
    L += ['', 'h=1 每日依預測分 10 組（0 = 預測最差）的平均預測 vs 實際：', '',
          '| 組 | 預測 | 實際 |', '|---|---|---|']
    for i, r in dec.iterrows():
        L.append(f'| {i} | {fmt(r["pr"], True)} | {fmt(r["ar"], True)} |')

    path = os.path.join(OUT, f'kronos_eval_{a.tag}.md')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(L) + '\n')
    print('\n'.join(L))
    plots(d, curves, ics, a.tag, max(H))


def plots(d, curves, ics, tag, hmax):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False
    fig, ax = plt.subplots(1, 2, figsize=(13, 4.5))
    for h, r in curves.items():
        idx = pd.to_datetime(r.index)
        ax[0].plot(idx, (1 + r['ex_net']).cumprod() - 1, label=f'前20 超額（扣成本），持有 {h} 天')
        ax[0].plot(idx, (1 + r['ex']).cumprod() - 1, ls='--', alpha=.6, label=f'前20 超額（未扣），持有 {h} 天')
    ax[0].axhline(0, c='grey', lw=.8); ax[0].legend(fontsize=8); ax[0].set_title('Kronos 選股對 150 檔等權的累積超額')
    for (h, name), ic in ics.items():
        if name == 'Kronos' and h in (1, hmax):
            s = ic.copy(); s.index = pd.to_datetime(s.index)
            ax[1].plot(s.rolling(20).mean(), label=f'h={h} 20 日滾動 IC')
    ax[1].axhline(0, c='grey', lw=.8); ax[1].legend(fontsize=8); ax[1].set_title('Kronos Rank IC')
    fig.tight_layout(); fig.savefig(os.path.join(OUT, f'kronos_{tag}_curves.png'), dpi=110)

    # sample K-line forecasts
    bars = pd.read_csv(os.path.join(BASE, 'raw', 'ohlcv.csv'), dtype={'code': str})
    codes = ['2330', '2454', '2317', '3017', '2382', '2881']
    origins = sorted(d['origin'].unique())
    picks = [origins[len(origins) // 4], origins[3 * len(origins) // 4]]
    fig, axes = plt.subplots(len(codes), len(picks), figsize=(13, 3.0 * len(codes)))
    for i, c in enumerate(codes):
        b = bars[bars['code'] == c].reset_index(drop=True)
        for j, o in enumerate(picks):
            axx = axes[i][j]
            k = b.index[b['date'] == o]
            if len(k) == 0:
                continue
            k = k[0]
            hist = b.iloc[max(0, k - 30): k + 1 + hmax]
            pr = d[(d['code'] == c) & (d['origin'] == o)].sort_values('h')
            candle(axx, range(len(hist)), hist['open'], hist['high'], hist['low'], hist['close'], alpha=1)
            off = min(30, k) + 1
            candle(axx, [off + h - 1 + 0.35 for h in pr['h']], pr['p_open'], pr['p_high'], pr['p_low'],
                   pr['p_close'], alpha=.55, w=.3, up='tab:orange', dn='tab:purple')
            axx.axvline(off - .5, c='grey', ls=':')
            axx.set_title(f'{c} 起點 {o}（右側淡色＝Kronos 預測 {hmax} 根）', fontsize=9)
            axx.set_xticks([])
    fig.tight_layout(); fig.savefig(os.path.join(OUT, f'kronos_{tag}_klines.png'), dpi=100)


def candle(ax, xs, o, h, l, c, alpha=1.0, w=.6, up='tab:red', dn='tab:green'):
    for x, oo, hh, ll, cc in zip(xs, o, h, l, c):
        col = up if cc >= oo else dn          # Taiwan colours: red up, green down
        ax.plot([x, x], [ll, hh], c=col, lw=.8, alpha=alpha)
        ax.add_patch(__import__('matplotlib').patches.Rectangle((x - w / 2, min(oo, cc)), w, abs(cc - oo) or 1e-6,
                                                               color=col, alpha=alpha))


if __name__ == '__main__':
    main()
