"""Cross-sectional analysis of perf_150.csv + out/panel.json -> markdown snippets in out/.

  out/a_summary.md     return distribution, beat-index counts, market and size splits
  out/a_groups.md      theme / sector / ai_exposure tables, quarterly rotation
  out/a_windows.md     stress and rebound windows; vol and beta terciles (150 vs old 41)
  out/a_ic.md          monthly rank IC of momentum / low-vol / beta / revenue signals
  out/a_snapshot.md    10/22 state: trend, drawdown, revenue, flows, liquidity
  out/a_detail.md      150-row table grouped by sector with one-line comments
  out/a_old41.md       comparison with research/universe_perf.csv (41 names, unadjusted)

Usage: python -I analyze_150.py
"""
import csv, json, math, os, sys, statistics as st, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import BASE, ROOT

OUT = os.path.join(BASE, 'out')
D = dt.date
rows = list(csv.DictReader(open(os.path.join(BASE, 'perf_150.csv'), encoding='utf-8-sig')))
for r in rows:
    for k, v in list(r.items()):
        if k in ('code', 'name', 'market', 'sector', 'sub_industry', 'ai_exposure', 'theme', 'first_date',
                 'mdd_peak', 'mdd_trough', 'high_1y_date', 'data_note', 'rev_latest_month'):
            continue
        try:
            r[k] = float(v) if v not in ('', 'None') else None
        except ValueError:
            pass
BY = {r['code']: r for r in rows}
P = json.load(open(os.path.join(OUT, 'panel.json'), encoding='utf-8'))
IM = json.load(open(os.path.join(OUT, 'index_metrics.json'), encoding='utf-8'))
CAL = [D.fromisoformat(x) for x in P['cal']]
IX = {d: i for i, d in enumerate(CAL)}
T = len(CAL) - 1
TW, TP = P['TAIEX'], P['TPEX']
OLD41 = {r['code']: r for r in csv.DictReader(open(os.path.join(ROOT, 'research', 'universe_perf.csv'), encoding='utf-8-sig'))}


def pct(x, d=1, sign=True):
    if x is None:
        return '—'
    return (f'{x * 100:+.{d}f}%' if sign else f'{x * 100:.{d}f}%')


def f2(x, d=2):
    return '—' if x is None else f'{x:.{d}f}'


def vals(rs, k):
    return [r[k] for r in rs if r.get(k) is not None]


def q(v, p):
    v = sorted(v)
    if not v:
        return None
    k = (len(v) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def rank(v):
    o = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2
        i = j + 1
    return r


def spearman(x, y):
    if len(x) < 8:
        return None
    rx, ry = rank(x), rank(y)
    mx, my = st.fmean(rx), st.fmean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None


def name(c):
    return f"{BY[c]['name']}"


def best_worst(rs, k):
    v = [r for r in rs if r.get(k) is not None]
    if not v:
        return '—', '—'
    b = max(v, key=lambda r: r[k])
    w = min(v, key=lambda r: r[k])
    return f"{b['name']} {pct(b[k], 0)}", f"{w['name']} {pct(w[k], 0)}"


def size_bucket(r):
    lr = int(r['list_rank'])
    if r['market'] == 'twse':
        return '上市 1–30' if lr <= 30 else ('上市 31–60' if lr <= 60 else '上市 61–100')
    return '上櫃 1–25' if lr <= 25 else '上櫃 26–50'


# ------------------------------------------------------------------ summary
def summary():
    L = ['## 報酬分布（還原權息）', '',
         '| 期間 | 平均 | 中位數 | P10 | P25 | P75 | P90 | 上漲檔數 | 贏加權 | 贏所屬市場指數 | 加權 | 櫃買 | 有效檔數 |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for h, lab in (('1m', '近 1 月'), ('3m', '近 3 月'), ('6m', '近 6 月'), ('ytd', '今年以來'), ('1y', '一年')):
        v = vals(rows, f'ret_{h}')
        bt = sum(1 for r in rows if r.get(f'xs_{h}_twii') is not None and r[f'xs_{h}_twii'] > 0)
        bm = sum(1 for r in rows if r.get(f'xs_{h}_mkt') is not None and r[f'xs_{h}_mkt'] > 0)
        L.append(f"| {lab} | {pct(st.fmean(v))} | {pct(st.median(v))} | {pct(q(v, .1))} | {pct(q(v, .25))} | {pct(q(v, .75))} | {pct(q(v, .9))} | "
                 f"{sum(1 for x in v if x > 0)} | {bt} | {bm} | {pct(IM['TAIEX']['ret_' + h])} | {pct(IM['TPEX']['ret_' + h])} | {len(v)} |")
    L += ['', '## 依市場與規模（一年，還原權息）', '',
          '| 分組 | 檔數 | 等權平均 | 中位數 | 贏加權 | 中位數 beta | 中位數一年波動 | 中位數最大回撤 | 中位數距高點 | 中位數 20 日均量（百萬元） |',
          '|---|---|---|---|---|---|---|---|---|---|']
    groups = {}
    for r in rows:
        groups.setdefault('上市' if r['market'] == 'twse' else '上櫃', []).append(r)
    for r in rows:
        groups.setdefault(size_bucket(r), []).append(r)
    for g in ('上市', '上櫃', '上市 1–30', '上市 31–60', '上市 61–100', '上櫃 1–25', '上櫃 26–50'):
        rs = groups[g]
        v = vals(rs, 'ret_1y')
        L.append(f"| {g} | {len(rs)} | {pct(st.fmean(v))} | {pct(st.median(v))} | {sum(1 for r in rs if (r.get('xs_1y_twii') or -1) > 0)}/{len(v)} | "
                 f"{f2(st.median(vals(rs, 'beta_1y')))} | {pct(st.median(vals(rs, 'vol_1y')), 0, False)} | {pct(st.median(vals(rs, 'mdd_1y')), 0)} | "
                 f"{pct(st.median(vals(rs, 'dd_from_1y_high')), 0)} | {st.median(vals(rs, 'adv20_ntd_m')):,.0f} |")
    srt = sorted([r for r in rows if r.get('ret_1y') is not None], key=lambda r: -r['ret_1y'])
    L += ['', '### 一年前 20 名', '', ' '.join(f"{r['name']}({r['code']}) {pct(r['ret_1y'], 0)}；" for r in srt[:20])]
    L += ['', '### 一年後 20 名', '', ' '.join(f"{r['name']}({r['code']}) {pct(r['ret_1y'], 0)}；" for r in srt[-20:][::-1])]
    # concentration of gains
    v = sorted(vals(rows, 'ret_1y'), reverse=True)
    L += ['', '### 其他統計', '', f"- 等權平均 {pct(st.fmean(v))}；去掉前 10 名後平均 {pct(st.fmean(v[10:]))}；去掉前 20 名後 {pct(st.fmean(v[20:]))}。",
          f"- 一年報酬 > +100% 的有 {sum(1 for x in v if x > 1)} 檔；> +300% 的有 {sum(1 for x in v if x > 3)} 檔；下跌的有 {sum(1 for x in v if x < 0)} 檔。"]
    md = vals(rows, 'mdd_1y')
    L += [f"- 一年最大回撤：中位數 {pct(st.median(md), 0)}；比加權（{pct(IM['TAIEX']['mdd_1y'], 0)}）更深的 {sum(1 for x in md if x < IM['TAIEX']['mdd_1y'])} 檔；"
          f"超過 −30% 的 {sum(1 for x in md if x < -.3)} 檔；超過 −50% 的 {sum(1 for x in md if x < -.5)} 檔"]
    for mk, lab in (('twse', '上市'), ('tpex', '上櫃')):
        rs = [r for r in rows if r['market'] == mk and r.get('ret_1y') is not None]
        L.append(f"- {lab}：list_rank（2026/7 市值排序）與一年報酬的 rank 相關 {spearman([r['list_rank'] for r in rs], [r['ret_1y'] for r in rs]):+.2f}（負值 = 排名越前面漲越多；這有後見之明，因為漲多的股票才會在 7 月排到前面）")
    rs = [r for r in rows if r.get('ret_1y') is not None]
    for k, lab in (('beta_1y', 'beta'), ('vol_1y', '一年波動'), ('mom_12_1', '12-1 動能')):
        xs = [(r[k], r['ret_1y']) for r in rs if r.get(k) is not None]
        L.append(f"- {lab} 與一年報酬的 rank 相關（同期，不是預測）：{spearman([a for a, b in xs], [b for a, b in xs]):+.2f}")
    t = BY['2330']
    L.append(f"- 台積電一年 {pct(t['ret_1y'])}，在 149 檔排第 {1 + sum(1 for r in rs if r['ret_1y'] > t['ret_1y'])} 名；beta {t['beta_1y']:.2f}；最大回撤 {pct(t['mdd_1y'])}")
    open(os.path.join(OUT, 'a_summary.md'), 'w', encoding='utf-8').write('\n'.join(L))


# ------------------------------------------------------------------ groups
def group_table(key, order=None, title=''):
    gs = {}
    for r in rows:
        gs.setdefault(r[key], []).append(r)
    keys = order or sorted(gs, key=lambda g: -st.median(vals(gs[g], 'ret_1y') or [0]))
    L = [f'## {title}', '',
         '| 分組 | 檔數 | 一年等權平均 | 中位數 | 截面標準差 | 贏加權 | 最好 | 最差 | 中位數 beta | 中位數一年波動 | 中位數最大回撤 | 中位數距高點 | 近 3 月中位數 | 近 1 月中位數 |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for g in keys:
        rs = gs[g]
        v = vals(rs, 'ret_1y')
        b, w = best_worst(rs, 'ret_1y')
        sd = st.pstdev(v) if len(v) > 1 else None
        L.append(f"| {g} | {len(rs)} | {pct(st.fmean(v), 0)} | {pct(st.median(v), 0)} | {pct(sd, 0, False) if sd is not None else '—'} | "
                 f"{sum(1 for r in rs if (r.get('xs_1y_twii') or -9) > 0)}/{len(v)} | {b} | {w} | {f2(st.median(vals(rs, 'beta_1y')))} | "
                 f"{pct(st.median(vals(rs, 'vol_1y')), 0, False)} | {pct(st.median(vals(rs, 'mdd_1y')), 0)} | {pct(st.median(vals(rs, 'dd_from_1y_high')), 0)} | "
                 f"{pct(st.median(vals(rs, 'ret_3m')), 1)} | {pct(st.median(vals(rs, 'ret_1m')), 1)} |")
    return L


def groups():
    L = group_table('theme', title='依主題（本報告分組）')
    L += [''] + group_table('ai_exposure', order=['核心', '相關', '無'], title='依 AI 曝險（universe.csv）')
    L += [''] + group_table('sector', title='依產業大類（universe.csv sector）')
    # rotation
    qs = [('q4_25', 'Q4-25（10/22 起）'), ('q1_26', 'Q1-26'), ('q2_26', 'Q2-26'), ('q3_26', 'Q3-26'), ('q4_26td', 'Q4-26（到 10/22）')]
    gs = {}
    for r in rows:
        gs.setdefault(r['theme'], []).append(r)
    order = sorted(gs, key=lambda g: -st.fmean(vals(gs[g], 'ret_1y')))
    L += ['', '## 分季輪動（主題內等權平均，還原權息；括號內為該季主題排名，1 = 最強）', '',
          '| 主題（檔數） | ' + ' | '.join(x[1] for x in qs) + ' | 一年 |', '|---|' + '---|' * (len(qs) + 1)]
    ranks = {}
    for qk, _ in qs:
        m = {g: st.fmean(vals(gs[g], qk)) for g in gs if vals(gs[g], qk)}
        for i, g in enumerate(sorted(m, key=lambda g: -m[g])):
            ranks[(g, qk)] = i + 1
    for g in order:
        cells = []
        for qk, _ in qs:
            v = vals(gs[g], qk)
            cells.append(f"{pct(st.fmean(v), 1)}（{ranks.get((g, qk), '—')}）" if v else '—')
        L.append(f"| {g}（{len(gs[g])}） | " + ' | '.join(cells) + f" | {pct(st.fmean(vals(gs[g], 'ret_1y')), 0)} |")
    for nm in ('TAIEX', 'TPEX'):
        L.append(f"| **{'加權指數' if nm == 'TAIEX' else '櫃買指數'}** | " + ' | '.join(pct(IM[nm][qk], 1) for qk, _ in qs) + f" | {pct(IM[nm]['ret_1y'], 0)} |")
    v150 = {qk: st.fmean(vals(rows, qk)) for qk, _ in qs}
    L.append('| **150 檔等權** | ' + ' | '.join(pct(v150[qk], 1) for qk, _ in qs) + f" | {pct(st.fmean(vals(rows, 'ret_1y')), 0)} |")
    # quarter leaders
    L += ['', '### 各季前 5 名與後 5 名個股', '']
    for qk, lab in qs:
        v = sorted([r for r in rows if r.get(qk) is not None], key=lambda r: -r[qk])
        L.append(f"- **{lab}** 前：" + '、'.join(f"{r['name']} {pct(r[qk], 0)}" for r in v[:5]) + "；後：" + '、'.join(f"{r['name']} {pct(r[qk], 0)}" for r in v[-5:][::-1]))
    # quarter-to-quarter rank persistence of themes
    pers = []
    for (a, _), (b, _) in zip(qs[:-1], qs[1:]):
        x = [st.fmean(vals(gs[g], a)) for g in order]
        y = [st.fmean(vals(gs[g], b)) for g in order]
        pers.append(f"{a}→{b} {spearman(x, y):+.2f}")
    L += ['', '主題排名的季對季 Spearman 相關（正 = 強者恆強，負 = 輪動）：' + '；'.join(pers)]
    # stock-level persistence
    pers2 = []
    for (a, _), (b, _) in zip(qs[:-1], qs[1:]):
        rs = [r for r in rows if r.get(a) is not None and r.get(b) is not None]
        pers2.append(f"{a}→{b} {spearman([r[a] for r in rs], [r[b] for r in rs]):+.2f}")
    L += ['', '個股季報酬排名的季對季 Spearman 相關：' + '；'.join(pers2)]
    open(os.path.join(OUT, 'a_groups.md'), 'w', encoding='utf-8').write('\n'.join(L))


# ------------------------------------------------------------------ windows / low vol
def series(c):
    return P['stocks'][c]['adj']


def at(arr, i, back=5):
    for k in range(i, max(i - back - 1, -1), -1):
        if arr[k] is not None:
            return arr[k]
    return None


def r_between(arr, i0, i1):
    a, b = at(arr, i0), at(arr, i1)
    return b / a - 1 if a and b else None


def vol_at(arr, end, n=60):
    r = [math.log(arr[i] / arr[i - 1]) for i in range(end - n + 1, end + 1) if arr[i] is not None and arr[i - 1] is not None]
    return st.pstdev(r) * math.sqrt(245) if len(r) >= n * 0.7 else None


def beta_at(arr, end, n=120):
    xs, ys = [], []
    for i in range(end - n + 1, end + 1):
        if arr[i] is not None and arr[i - 1] is not None:
            xs.append(TW[i] / TW[i - 1] - 1)
            ys.append(arr[i] / arr[i - 1] - 1)
    if len(xs) < n * 0.7:
        return None
    mx, my = st.fmean(xs), st.fmean(ys)
    return sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / sum((a - mx) ** 2 for a in xs)


def terciles(codes, sig, i0, i1):
    v = [(c, sig[c], r_between(series(c), i0, i1)) for c in codes if sig.get(c) is not None]
    v = [x for x in v if x[2] is not None]
    v.sort(key=lambda x: x[1])
    n = len(v)
    lo, mid, hi = v[:n // 3], v[n // 3:2 * n // 3], v[2 * n // 3:]
    m = lambda g: (st.fmean([x[2] for x in g]), st.median([x[2] for x in g]))
    return m(lo), m(mid), m(hi), n, spearman([x[1] for x in v], [x[2] for x in v])


WINDOWS = [('3 月戰爭（2/26→3/31）', D(2026, 2, 26), D(2026, 3, 31), 'S'),
           ('6–7 月崩跌（6/22→7/30）', D(2026, 6, 22), D(2026, 7, 30), 'S'),
           ('10 月修正（10/6→10/22）', D(2026, 10, 6), D(2026, 10, 22), 'S'),
           ('停火反彈（3/31→6/22）', D(2026, 3, 31), D(2026, 6, 22), 'R'),
           ('8–9 月反彈（7/30→10/6）', D(2026, 7, 30), D(2026, 10, 6), 'R')]
OLD_WINDOWS = [('舊報告：4–5 月反彈（3/31→5/29）', D(2026, 3, 31), D(2026, 5, 29), 'R'),
               ('舊報告：8–9 月反彈（7/30→9/30）', D(2026, 7, 30), D(2026, 9, 30), 'R')]


def windows():
    allc = [r['code'] for r in rows]
    old = [c for c in allc if c in OLD41]
    L = ['## 跌段與反彈段：低波動與低 beta 分組（等權平均／中位數）', '',
         '分組依據：區間起點前 60 日年化波動（或前 120 日 beta），每段重新分三組。', '',
         '| 區間 | 加權 | 櫃買 | 樣本 | 低波動組 | 中波動組 | 高波動組 | 高−低 | 波動與報酬 rank 相關 | 低 beta 組 | 高 beta 組 |',
         '|---|---|---|---|---|---|---|---|---|---|---|']
    for lab, a, b, kind in WINDOWS + OLD_WINDOWS:
        i0, i1 = IX[a], IX[b]
        for samp, cs in (('150', allc), ('舊 41', old)):
            vs = {c: vol_at(series(c), i0) for c in cs}
            bs = {c: beta_at(series(c), i0) for c in cs}
            lo, mid, hi, n, rho = terciles(cs, vs, i0, i1)
            blo, _, bhi, _, _ = terciles(cs, bs, i0, i1)
            L.append(f"| {lab} | {pct(TW[i1] / TW[i0] - 1)} | {pct(TP[i1] / TP[i0] - 1)} | {samp}（{n}） | {pct(lo[0])}／{pct(lo[1])} | {pct(mid[0])} | "
                     f"{pct(hi[0])}／{pct(hi[1])} | {pct(hi[0] - lo[0], 1)} | {rho:+.2f} | {pct(blo[0])} | {pct(bhi[0])} |")
    # by theme in windows
    gs = {}
    for r in rows:
        gs.setdefault(r['theme'], []).append(r['code'])
    L += ['', '## 各主題在跌段／反彈段的等權平均', '',
          '| 主題 | ' + ' | '.join(w[0] for w in WINDOWS) + ' | 跌段平均 | 反彈段平均 |', '|---|' + '---|' * (len(WINDOWS) + 2)]
    tab = []
    for g, cs in gs.items():
        cells, s_, r_ = [], [], []
        for lab, a, b, kind in WINDOWS:
            v = [x for x in (r_between(series(c), IX[a], IX[b]) for c in cs) if x is not None]
            m = st.fmean(v) if v else None
            cells.append(m)
            (s_ if kind == 'S' else r_).append(m)
        tab.append((g, cells, st.fmean([x for x in s_ if x is not None]), st.fmean([x for x in r_ if x is not None])))
    for g, cells, sm, rm in sorted(tab, key=lambda x: -x[2]):
        L.append(f"| {g}（{len(gs[g])}） | " + ' | '.join(pct(x, 1) for x in cells) + f" | {pct(sm, 1)} | {pct(rm, 1)} |")
    L.append('| **加權** | ' + ' | '.join(pct(TW[IX[b]] / TW[IX[a]] - 1, 1) for _, a, b, _ in WINDOWS) + ' | | |')
    L.append('| **櫃買** | ' + ' | '.join(pct(TP[IX[b]] / TP[IX[a]] - 1, 1) for _, a, b, _ in WINDOWS) + ' | | |')
    # ai exposure
    L += ['', '## AI 曝險分組在各區間的等權平均', '', '| 分組 | ' + ' | '.join(w[0] for w in WINDOWS) + ' |', '|---|' + '---|' * len(WINDOWS)]
    for g in ('核心', '相關', '無'):
        cs = [r['code'] for r in rows if r['ai_exposure'] == g]
        cells = []
        for lab, a, b, kind in WINDOWS:
            v = [x for x in (r_between(series(c), IX[a], IX[b]) for c in cs) if x is not None]
            cells.append(pct(st.fmean(v), 1))
        L.append(f'| {g}（{len(cs)}） | ' + ' | '.join(cells) + ' |')
    # top/bottom per window
    L += ['', '## 各區間個股前 8 名／後 8 名', '']
    for lab, a, b, kind in WINDOWS:
        v = sorted([(c, r_between(series(c), IX[a], IX[b])) for c in allc], key=lambda x: -(x[1] if x[1] is not None else -9))
        v = [x for x in v if x[1] is not None]
        L.append(f"- **{lab}**：前 " + '、'.join(f"{name(c)} {pct(x, 0)}" for c, x in v[:8]) + "；後 " + '、'.join(f"{name(c)} {pct(x, 0)}" for c, x in v[-8:][::-1]))
        beat = sum(1 for c, x in v if x > TW[IX[b]] / TW[IX[a]] - 1)
        L.append(f"  贏加權 {beat}/{len(v)} 檔；上漲 {sum(1 for c, x in v if x > 0)} 檔")
    # "held up in stress AND bounced in rebound"
    L += ['', '## 跌段抗跌、反彈也跟上的個股（跌段平均超額 > 0 且反彈段平均超額 > 0，相對加權）', '']
    good = []
    for c in allc:
        s_x, r_x = [], []
        for lab, a, b, kind in WINDOWS:
            x = r_between(series(c), IX[a], IX[b])
            if x is None:
                break
            (s_x if kind == 'S' else r_x).append(x - (TW[IX[b]] / TW[IX[a]] - 1))
        else:
            good.append((c, st.fmean(s_x), st.fmean(r_x)))
    both = sorted([g for g in good if g[1] > 0 and g[2] > 0], key=lambda g: -(g[1] + g[2]))
    L.append(f"共 {len(both)} 檔：" + '、'.join(f"{name(c)}（跌段 {pct(s, 0)}／反彈 {pct(r, 0)}）" for c, s, r in both))
    defend = sorted([g for g in good if g[1] > 0 and g[2] <= 0], key=lambda g: -g[1])
    L.append('')
    L.append(f"只抗跌、反彈落後 {len(defend)} 檔：" + '、'.join(f"{name(c)}（{pct(s, 0)}／{pct(r, 0)}）" for c, s, r in defend[:25]))
    attack = sorted([g for g in good if g[1] <= 0 and g[2] > 0], key=lambda g: -g[2])
    L.append('')
    L.append(f"跌段跌更多、反彈領先 {len(attack)} 檔（前 25）：" + '、'.join(f"{name(c)}（{pct(s, 0)}／{pct(r, 0)}）" for c, s, r in attack[:25]))
    worst = [g for g in good if g[1] <= 0 and g[2] <= 0]
    L.append('')
    L.append(f"兩邊都落後 {len(worst)} 檔：" + '、'.join(f"{name(c)}（{pct(s, 0)}／{pct(r, 0)}）" for c, s, r in sorted(worst, key=lambda g: g[1] + g[2])))
    open(os.path.join(OUT, 'a_windows.md'), 'w', encoding='utf-8').write('\n'.join(L))


# ------------------------------------------------------------------ IC
def month_ends():
    me = []
    for i in range(1, len(CAL)):
        if CAL[i].month != CAL[i - 1].month:
            me.append(i - 1)
    return [i for i in me if D(2025, 10, 1) <= CAL[i] <= D(2026, 9, 30)]


def rev_known(code, i):
    """Revenue YoY stats known at month-end index i: latest revenue month = month before CAL[i]'s month.
    Financials are excluded: their monthly 'revenue' swings with investment gains and is not comparable."""
    if BY[code]['theme'] == '金融':
        return None, None, None, None
    rev = P['stocks'][code]['rev']
    d = CAL[i]
    y, m = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    g = lambda yy, mm: rev.get(f'{yy}-{mm}')
    def mb(yy, mm, k):
        mm -= k
        while mm <= 0:
            mm += 12
            yy -= 1
        return yy, mm
    cur = [mb(y, m, k) for k in range(3)]
    prv = [mb(y, m, k) for k in range(3, 6)]
    def ssum(ms):
        a = [g(*x) for x in ms]
        return sum(a) if all(v is not None for v in a) else None
    a, b = g(y, m), g(y - 1, m)
    yoy1 = a / b - 1 if a and b and b > 0 else None
    a, b = ssum(cur), ssum([(yy - 1, mm) for yy, mm in cur])
    yoy3 = a / b - 1 if a and b and b > 0 else None
    a2, b2 = ssum(prv), ssum([(yy - 1, mm) for yy, mm in prv])
    yoyp = a2 / b2 - 1 if a2 and b2 and b2 > 0 else None
    acc = yoy3 - yoyp if yoy3 is not None and yoyp is not None else None
    last12 = [g(*mb(y, m, k)) for k in range(1, 13)]
    newhigh = (1.0 if g(y, m) >= max(last12) else 0.0) if g(y, m) and all(v is not None for v in last12) else None
    return yoy1, yoy3, acc, newhigh


def signals(c, i):
    s = series(c)
    out = {}
    out['mom_5d'] = r_between(s, i - 5, i) if s[i - 5] is not None else None
    out['mom_1m'] = r_between(s, i - 21, i) if s[i - 21] is not None else None
    out['mom_3m'] = r_between(s, i - 63, i) if s[i - 63] is not None else None
    out['mom_6_1'] = r_between(s, i - 126, i - 21) if s[i - 126] is not None else None
    out['mom_12_1'] = r_between(s, i - 252, i - 21) if i >= 252 and s[i - 252] is not None else None
    v = vol_at(s, i)
    out['low_vol_60d'] = -v if v is not None else None
    # design doc §6.3 price_momentum: (P[t-5] / P[t-65] - 1) / sigma60
    out['mom_design'] = (r_between(s, i - 65, i - 5) / v) if (v and s[i - 65] is not None and s[i - 5] is not None) else None
    out['beta_120d'] = beta_at(s, i)
    y1, y3, acc, nh = rev_known(c, i)
    out['rev_yoy_1m'], out['rev_yoy_3m'], out['rev_accel'], out['rev_new_high'] = y1, y3, acc, nh
    return out


SIG_LABEL = {'mom_5d': '5 日報酬（短期反轉檢查）', 'mom_1m': '1 個月報酬', 'mom_3m': '3 個月報酬', 'mom_6_1': '6-1 個月動能',
             'mom_12_1': '12-1 個月動能', 'mom_design': '設計文件動能 (P[t-5]/P[t-65]-1)/σ60', 'low_vol_60d': '低波動（−60 日波動）', 'beta_120d': '120 日 beta',
             'rev_yoy_1m': '最新月營收年增', 'rev_yoy_3m': '近 3 月營收年增', 'rev_accel': '營收年增加速',
             'rev_new_high': '營收創 12 個月新高（0/1）'}


def ic():
    me = month_ends()
    periods = []
    for k, i in enumerate(me):
        j = me[k + 1] if k + 1 < len(me) else T
        periods.append((i, j))
    allc = [r['code'] for r in rows]
    old = [c for c in allc if c in OLD41]
    res = {}
    for samp, cs in (('150', allc), ('舊 41', old), ('上市 100', [c for c in allc if BY[c]['market'] == 'twse']),
                     ('AI 核心+相關 90', [c for c in allc if BY[c]['ai_exposure'] in ('核心', '相關')])):
        for i, j in periods:
            sig = {c: signals(c, i) for c in cs}
            fwd = {c: r_between(series(c), i, j) for c in cs}
            for name_ in SIG_LABEL:
                xs = [(sig[c][name_], fwd[c]) for c in cs if sig[c][name_] is not None and fwd[c] is not None]
                if len(xs) < 10:
                    continue
                icv = spearman([a for a, b in xs], [b for a, b in xs])
                xs.sort(key=lambda t: t[0])
                n5 = max(1, len(xs) // 5)
                if {a for a, b in xs} <= {0.0, 1.0}:     # binary signal: mean(1) - mean(0)
                    g1, g0 = [b for a, b in xs if a == 1.0], [b for a, b in xs if a == 0.0]
                    spread = (st.fmean(g1) - st.fmean(g0)) if g1 and g0 else 0.0
                else:
                    spread = st.fmean([b for a, b in xs[-n5:]]) - st.fmean([b for a, b in xs[:n5]])
                res.setdefault((samp, name_), []).append((CAL[i], icv, spread, TW[j] / TW[i] - 1))
    L = ['## 月度 rank IC（月底排名 → 下個月報酬；2025/10 底到 2026/9 底，共 12 期，最後一期只到 10/22）', '',
         'IC = 訊號排名與下月報酬排名的 Spearman 相關；t = 平均 IC ÷ (IC 標準差 ÷ √期數)；多空價差 = 訊號最高 1/5 減最低 1/5 的下月等權報酬。營收用「月底當時已公布」的上個月營收（法定 10 日前公布）。', '',
         '| 訊號 | 樣本 | 平均 IC | t 值 | IC > 0 期數 | 上漲月平均 IC | 下跌月平均 IC | 平均多空價差（月） |', '|---|---|---|---|---|---|---|---|']
    for name_ in SIG_LABEL:
        for samp in ('150', '舊 41', '上市 100', 'AI 核心+相關 90'):
            v = res.get((samp, name_))
            if not v:
                continue
            ics = [x[1] for x in v]
            m = st.fmean(ics)
            t = m / (st.stdev(ics) / math.sqrt(len(ics))) if len(ics) > 2 and st.stdev(ics) > 0 else float('nan')
            up = [x[1] for x in v if x[3] > 0]
            dn = [x[1] for x in v if x[3] <= 0]
            L.append(f"| {SIG_LABEL[name_]} | {samp} | {m:+.3f} | {t:+.2f} | {sum(1 for x in ics if x > 0)}/{len(ics)} | "
                     f"{(st.fmean(up) if up else float('nan')):+.3f}（{len(up)}） | {(st.fmean(dn) if dn else float('nan')):+.3f}（{len(dn)}） | {pct(st.fmean([x[2] for x in v]), 1)} |")
    L += ['', '### 150 檔：各期 IC 明細', '', '| 月底 | 下月加權 | ' + ' | '.join(SIG_LABEL[s] for s in ('mom_1m', 'mom_3m', 'mom_6_1', 'mom_12_1', 'low_vol_60d', 'beta_120d', 'rev_yoy_3m', 'rev_accel')) + ' |',
          '|---|---|' + '---|' * 8]
    for k in range(len(periods)):
        cells = []
        for s in ('mom_1m', 'mom_3m', 'mom_6_1', 'mom_12_1', 'low_vol_60d', 'beta_120d', 'rev_yoy_3m', 'rev_accel'):
            v = res.get(('150', s))
            cells.append(f'{v[k][1]:+.2f}' if v and k < len(v) else '—')
        v0 = res[('150', 'mom_1m')][k]
        L.append(f"| {v0[0]} | {pct(v0[3], 1)} | " + ' | '.join(cells) + ' |')
    # how much do the monthly IC series co-move? (momentum vs beta vs low-vol)
    keys = ['mom_1m', 'mom_3m', 'mom_design', 'mom_6_1', 'mom_12_1', 'low_vol_60d', 'beta_120d', 'rev_yoy_3m', 'rev_accel']
    ser = {k: [x[1] for x in res[('150', k)]] for k in keys}
    def pear(a, b):
        ma_, mb_ = st.fmean(a), st.fmean(b)
        return sum((x - ma_) * (y - mb_) for x, y in zip(a, b)) / math.sqrt(sum((x - ma_) ** 2 for x in a) * sum((y - mb_) ** 2 for y in b))
    L += ['', '### 150 檔：各訊號月度 IC 序列彼此的相關係數（接近 ±1 表示兩個訊號其實是同一個押注）', '',
          '| | ' + ' | '.join(SIG_LABEL[k] for k in keys) + ' |', '|---|' + '---|' * len(keys)]
    for a in keys:
        L.append(f'| {SIG_LABEL[a]} | ' + ' | '.join(f'{pear(ser[a], ser[b]):+.2f}' for b in keys) + ' |')
    # cross-sectional correlation between signals at each month-end (average)
    allc2 = [r['code'] for r in rows]
    cc = {('mom_6_1', 'beta_120d'): [], ('mom_design', 'beta_120d'): [], ('mom_6_1', 'low_vol_60d'): [], ('mom_12_1', 'beta_120d'): [],
          ('rev_yoy_3m', 'beta_120d'): [], ('rev_accel', 'beta_120d'): [], ('rev_yoy_3m', 'mom_6_1'): []}
    for i, j in periods:
        sig = {c: signals(c, i) for c in allc2}
        for (a, b) in cc:
            xs = [(sig[c][a], sig[c][b]) for c in allc2 if sig[c][a] is not None and sig[c][b] is not None]
            cc[(a, b)].append(spearman([x for x, y in xs], [y for x, y in xs]))
    L += ['', '各月底「訊號之間」的截面 rank 相關（12 期平均）：' + '；'.join(f'{SIG_LABEL[a]} vs {SIG_LABEL[b]} {st.fmean(v):+.2f}' for (a, b), v in cc.items())]
    open(os.path.join(OUT, 'a_ic.md'), 'w', encoding='utf-8').write('\n'.join(L))
    json.dump({f'{a}|{b}': [(str(x[0]), x[1], x[2], x[3]) for x in v] for (a, b), v in res.items()},
              open(os.path.join(OUT, 'ic_raw.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)


# ------------------------------------------------------------------ snapshot
def snapshot():
    n = len(rows)
    L = ['## 10/22 現況', '']
    for k, lab in (('px_vs_ma20', '月線（20 日）'), ('px_vs_ma60', '季線（60 日）'), ('px_vs_ma120', '半年線（120 日）')):
        v = vals(rows, k)
        L.append(f"- 站上{lab}：{sum(1 for x in v if x > 0)}/{len(v)} 檔（加權 {pct(IM['TAIEX'][k])}，櫃買 {pct(IM['TPEX'][k])}）")
    allbelow = [r for r in rows if all((r.get(k) or 0) < 0 for k in ('px_vs_ma20', 'px_vs_ma60', 'px_vs_ma120'))]
    allabove = [r for r in rows if all((r.get(k) or 0) > 0 for k in ('px_vs_ma20', 'px_vs_ma60', 'px_vs_ma120'))]
    L.append(f"- 三條均線都站上：{len(allabove)} 檔；三條都跌破：{len(allbelow)} 檔")
    v = vals(rows, 'dd_from_1y_high')
    L.append(f"- 距一年高點：中位數 {pct(st.median(v), 0)}；在高點 5% 以內 {sum(1 for x in v if x > -.05)} 檔；跌超過 30% {sum(1 for x in v if x < -.3)} 檔；超過 50% {sum(1 for x in v if x < -.5)} 檔")
    hi_dates = [r['high_1y_date'] for r in rows]
    by_m = {}
    for d in hi_dates:
        by_m[d[:7]] = by_m.get(d[:7], 0) + 1
    L.append('- 一年高點出現的月份：' + '、'.join(f'{k} {v}' for k, v in sorted(by_m.items())))
    ab = sorted(allabove, key=lambda r: -(r['ret_1m'] or 0))
    L.append('- 三線之上：' + '、'.join(f"{r['name']}" for r in ab))
    L.append('- 三線之下（依距高點排序）：' + '、'.join(f"{r['name']} {pct(r['dd_from_1y_high'], 0)}" for r in sorted(allbelow, key=lambda r: r['dd_from_1y_high'])))
    # revenue
    rv = [r for r in rows if r.get('rev_yoy_3m') is not None and r['theme'] != '金融']   # financial 'revenue' not comparable
    L += ['', '### 營收（2026/9 為最新）', '',
          f"- 有營收資料（不含金融 18 檔）：{len(rv)} 檔；最新月份分布：" + '、'.join(f"{k} {v}" for k, v in sorted({r['rev_latest_month']: sum(1 for x in rows if x.get('rev_latest_month') == r['rev_latest_month']) for r in rows if r.get('rev_latest_month')}.items())),
          f"- 近 3 月營收年增中位數 {pct(st.median(vals(rv, 'rev_yoy_3m')), 0)}；> +50% 的 {sum(1 for r in rv if r['rev_yoy_3m'] > .5)} 檔；衰退的 {sum(1 for r in rv if r['rev_yoy_3m'] < 0)} 檔；"
          f"最新月營收創 12 個月新高 {sum(1 for r in rv if r.get('rev_12m_high') == 1)} 檔；年增加速（近 3 月 − 前 3 月）> 0 的 {sum(1 for r in rv if (r.get('rev_accel') or 0) > 0)} 檔"]
    gs = {}
    for r in rv:
        gs.setdefault(r['theme'], []).append(r)
    L += ['', '| 主題 | 近 3 月營收年增中位數 | 年增加速中位數 | 創 12 月新高檔數 | 最強 | 最弱 |', '|---|---|---|---|---|---|']
    for g in sorted(gs, key=lambda g: -st.median(vals(gs[g], 'rev_yoy_3m'))):
        b, w = best_worst(gs[g], 'rev_yoy_3m')
        L.append(f"| {g} | {pct(st.median(vals(gs[g], 'rev_yoy_3m')), 0)} | {pct(st.median(vals(gs[g], 'rev_accel') or [0]), 0)} | "
                 f"{sum(1 for r in gs[g] if r.get('rev_12m_high') == 1)}/{len(gs[g])} | {b} | {w} |")
    top = sorted(rv, key=lambda r: -r['rev_yoy_3m'])[:20]
    L.append('')
    L.append('近 3 月營收年增前 20：' + '、'.join(f"{r['name']} {pct(r['rev_yoy_3m'], 0)}" for r in top))
    acc = sorted([r for r in rv if r.get('rev_accel') is not None], key=lambda r: -r['rev_accel'])
    L.append('')
    L.append('年增加速（近 3 月年增 − 前 3 月年增）前 15：' + '、'.join(f"{r['name']} {pct(r['rev_accel'], 0)}" for r in acc[:15]))
    L.append('')
    L.append('年增減速最多 10：' + '、'.join(f"{r['name']} {pct(r['rev_accel'], 0)}" for r in acc[-10:][::-1]))
    bot = sorted(rv, key=lambda r: r['rev_yoy_3m'])[:15]
    L.append('')
    L.append('近 3 月營收年增後 15：' + '、'.join(f"{r['name']} {pct(r['rev_yoy_3m'], 0)}" for r in bot))
    # revenue vs price
    xs = [(r['rev_yoy_3m'], r['ret_3m']) for r in rv if r.get('ret_3m') is not None]
    L.append('')
    L.append(f"近 3 月營收年增 與 近 3 月股價報酬的 rank 相關：{spearman([a for a, b in xs], [b for a, b in xs]):+.2f}（同期，不是預測）")
    xs = [(r['rev_yoy_3m'], r['ret_1y']) for r in rv if r.get('ret_1y') is not None]
    L.append(f"近 3 月營收年增 與 一年股價報酬的 rank 相關：{spearman([a for a, b in xs], [b for a, b in xs]):+.2f}")
    # flows
    fl = [r for r in rows if r.get('foreign_net_20d_pct') is not None]
    if fl:
        L += ['', '### 法人籌碼（買賣超金額 ÷ 同期成交金額）', '']
        for k, lab in (('foreign_net_20d_pct', '外資 20 日'), ('foreign_net_60d_pct', '外資 60 日'), ('trust_net_20d_pct', '投信 20 日'), ('trust_net_60d_pct', '投信 60 日')):
            v = sorted([r for r in fl if r.get(k) is not None], key=lambda r: -r[k])
            if not v:
                continue
            L.append(f"- **{lab}**：中位數 {pct(st.median(vals(v, k)), 1)}；淨買 {sum(1 for r in v if r[k] > 0)} 檔。前 10：" + '、'.join(f"{r['name']} {pct(r[k], 1)}" for r in v[:10])
                     + '；後 10：' + '、'.join(f"{r['name']} {pct(r[k], 1)}" for r in v[-10:][::-1]))
        if not vals(fl, 'foreign_net_60d_ntd_m'):
            fl = []
    if fl:
        tot_f = sum(vals(fl, 'foreign_net_60d_ntd_m'))
        tot_t = sum(vals(fl, 'trust_net_60d_ntd_m'))
        L.append(f"- 150 檔合計 60 日：外資 {tot_f / 100:,.0f} 億元、投信 {tot_t / 100:,.0f} 億元；20 日：外資 {sum(vals(fl, 'foreign_net_20d_ntd_m')) / 100:,.0f} 億、投信 {sum(vals(fl, 'trust_net_20d_ntd_m')) / 100:,.0f} 億")
        big_f = sorted(fl, key=lambda r: r['foreign_net_60d_ntd_m'])
        L.append('- 外資 60 日賣超金額最大：' + '、'.join(f"{r['name']} {r['foreign_net_60d_ntd_m'] / 100:,.0f} 億" for r in big_f[:8]))
        L.append('- 外資 60 日買超金額最大：' + '、'.join(f"{r['name']} {r['foreign_net_60d_ntd_m'] / 100:,.0f} 億" for r in big_f[-8:][::-1]))
        big_t = sorted(fl, key=lambda r: -r['trust_net_60d_ntd_m'])
        L.append('- 投信 60 日買超金額最大：' + '、'.join(f"{r['name']} {r['trust_net_60d_ntd_m'] / 100:,.0f} 億" for r in big_t[:10]))
        L.append('- 投信 60 日賣超金額最大：' + '、'.join(f"{r['name']} {r['trust_net_60d_ntd_m'] / 100:,.0f} 億" for r in big_t[-6:][::-1]))
        for k in ('foreign_net_20d_pct', 'trust_net_20d_pct'):
            xs = [(r[k], r['ret_1m']) for r in fl if r.get(k) is not None and r.get('ret_1m') is not None]
            L.append(f"- {k} 與近 1 月報酬的 rank 相關（同期）：{spearman([a for a, b in xs], [b for a, b in xs]):+.2f}")
    # liquidity
    v = sorted(rows, key=lambda r: r['adv20_ntd_m'] or 0)
    L += ['', '### 流動性（20 日平均成交金額）', '',
          f"- 中位數 {st.median(vals(rows, 'adv20_ntd_m')):,.0f} 百萬元；P10 {q(vals(rows, 'adv20_ntd_m'), .1):,.0f}；P90 {q(vals(rows, 'adv20_ntd_m'), .9):,.0f}",
          f"- < 3 億元：{sum(1 for r in rows if (r['adv20_ntd_m'] or 0) < 300)} 檔；< 1 億元：{sum(1 for r in rows if (r['adv20_ntd_m'] or 0) < 100)} 檔",
          '- 最低 20 檔：' + '、'.join(f"{r['name']} {r['adv20_ntd_m']:,.0f}" for r in v[:20]),
          '- 最高 10 檔：' + '、'.join(f"{r['name']} {r['adv20_ntd_m']:,.0f}" for r in v[-10:][::-1])]
    # valuation
    pe = [r for r in rows if r.get('pe')]
    L += ['', '### 估值（10/22，本益比為近四季）', '',
          f"- 有本益比 {len(pe)} 檔，中位數 {st.median(vals(pe, 'pe')):.1f} 倍；> 50 倍 {sum(1 for r in pe if r['pe'] > 50)} 檔；< 12 倍 {sum(1 for r in pe if r['pe'] < 12)} 檔",
          '- 本益比最高 10：' + '、'.join(f"{r['name']} {r['pe']:.0f}" for r in sorted(pe, key=lambda r: -r['pe'])[:10]),
          '- 本益比最低 10：' + '、'.join(f"{r['name']} {r['pe']:.1f}" for r in sorted(pe, key=lambda r: r['pe'])[:10])]
    gs = {}
    for r in pe:
        gs.setdefault(r['theme'], []).append(r)
    L.append('- 各主題本益比中位數：' + '、'.join(f"{g} {st.median(vals(gs[g], 'pe')):.0f}" for g in sorted(gs, key=lambda g: -st.median(vals(gs[g], 'pe')))))
    open(os.path.join(OUT, 'a_snapshot.md'), 'w', encoding='utf-8').write('\n'.join(L))


# ------------------------------------------------------------------ detail + comments
def comment(r):
    tw = IM['TAIEX']
    parts = []
    x = r.get('xs_1y_twii')
    s_x = [r[k] - tw[k] for k in ('stress_0226_0331', 'stress_0622_0730', 'stress_1006_1022') if r.get(k) is not None]
    r_x = [r[k] - tw[k] for k in ('rebound_0331_0622', 'rebound_0730_1006') if r.get(k) is not None]
    sx = st.fmean(s_x) if s_x else None
    rx = st.fmean(r_x) if r_x else None
    if x is None:
        parts.append('上市櫃未滿一年')
    elif x > 2:
        parts.append('一年漲幅數倍、遠超大盤')
    elif x > 0.5:
        parts.append('一年大幅領先大盤')
    elif x > 0.1:
        parts.append('一年領先大盤')
    elif x > -0.1:
        parts.append('一年與大盤相近')
    elif x > -0.4:
        parts.append('一年落後大盤')
    else:
        parts.append('一年大幅落後')
    if sx is not None and rx is not None:
        if sx > 0.02 and rx < -0.05:
            parts.append('跌段抗跌但反彈落後')
        elif sx > 0.02 and rx >= -0.05:
            parts.append('跌段抗跌、反彈也跟上')
        elif sx < -0.05 and rx > 0.05:
            parts.append('跌段跌得重、反彈也猛')
        elif sx < -0.05:
            parts.append('跌段跌得重')
        elif rx > 0.1:
            parts.append('反彈段領漲')
    b = r.get('beta_1y')
    if b is not None and b < 0.5:
        parts.append(f'beta {b:.2f} 防守')
    elif b is not None and b > 1.6:
        parts.append(f'高 beta {b:.2f}')
    dd = r.get('dd_from_1y_high')
    ma20, ma60 = r.get('px_vs_ma20'), r.get('px_vs_ma60')
    if dd is not None and dd > -0.03:
        parts.append('在一年高點附近')
    elif dd is not None and dd < -0.4:
        parts.append(f'距高點 {dd * 100:.0f}%')
    elif ma20 is not None and ma60 is not None:
        if ma20 < 0 and ma60 < 0:
            parts.append('跌破月季線')
        elif ma20 > 0 and ma60 > 0:
            parts.append('站穩月季線')
    y3 = r.get('rev_yoy_3m')
    if y3 is not None:
        if y3 > 0.5:
            parts.append(f'營收近 3 月年增 {y3 * 100:.0f}%')
        elif y3 < -0.1:
            parts.append(f'營收近 3 月年減 {abs(y3) * 100:.0f}%')
    a = r.get('adv20_ntd_m')
    if a is not None and a < 300:
        parts.append('成交偏薄')
    return '，'.join(parts)


def detail():
    secs = {}
    for r in rows:
        secs.setdefault(r['sector'], []).append(r)
    order = sorted(secs, key=lambda s: -len(secs[s]))
    L = ['## 150 檔明細（依 sector 分組，組內依一年報酬排序；報酬皆還原權息）', '',
         '欄位：一年／今年／3 月／1 月報酬；Beta；一年最大回撤；距一年高點；20 日均成交金額（百萬元）；近 3 月營收年增。', '']
    for sname in order:
        rs = sorted(secs[sname], key=lambda r: -(r['ret_1y'] if r['ret_1y'] is not None else -9))
        L += [f'### {sname}（{len(rs)} 檔）', '',
              '| 代號 | 名稱 | 市場 | AI | 一年 | 今年 | 3 月 | 1 月 | Beta | 最大回撤 | 距高點 | 均量 | 營收 3 月年增 | 短評 |',
              '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
        for r in rs:
            L.append(f"| {r['code']} | {r['name']} | {'上市' if r['market'] == 'twse' else '上櫃'} | {r['ai_exposure']} | {pct(r['ret_1y'], 0)} | {pct(r['ret_ytd'], 0)} | "
                     f"{pct(r['ret_3m'], 0)} | {pct(r['ret_1m'], 0)} | {f2(r['beta_1y'])} | {pct(r['mdd_1y'], 0)} | {pct(r['dd_from_1y_high'], 0)} | "
                     f"{(r['adv20_ntd_m'] or 0):,.0f} | {pct(r.get('rev_yoy_3m'), 0)} | {comment(r)} |")
        L.append('')
    open(os.path.join(OUT, 'a_detail.md'), 'w', encoding='utf-8').write('\n'.join(L))


# ------------------------------------------------------------------ old 41 comparison
def old41():
    L = ['## 與舊報告 41 檔比較（舊：未還原現金股利；新：ret_1y 為還原權息，ret_1y_price 為只還原分割／股票股利）', '',
         '| 代號 | 名稱 | 舊一年 | 新（價格） | 新（還原） | 還原−價格 | 新價格−舊 | 舊 10/22 收盤 | 新 10/22 收盤 | 說明 |', '|---|---|---|---|---|---|---|---|---|---|']
    issues = []
    for c, o in OLD41.items():
        r = BY.get(c)
        old1y = float(o['ret_1y'])
        newp, newa = r['ret_1y_price'], r['ret_1y']
        oc, nc = float(o['close_20261022']), r['close_raw']
        note = ''
        gap = (newp - old1y) / (1 + old1y) if newp is not None else None   # relative difference in growth factor
        if abs(oc - nc) > 0.01 * nc:
            note = '收盤價不同'
        if gap is not None and abs(gap) > 0.01:
            note = (note + '；' if note else '') + f'價格報酬差 {gap * 100:+.1f}%（成長倍數）'
            issues.append(c)
        L.append(f"| {c} | {r['name']} | {pct(old1y, 1)} | {pct(newp, 1)} | {pct(newa, 1)} | {pct(newa - newp, 1)} | {pct(newp - old1y, 1)} | {oc:g} | {nc:g} | {note} |")
    L.append('')
    L.append(f"價格報酬（成長倍數）差異超過 1% 的：{len(issues)} 檔：{'、'.join(name(c) for c in issues)}")
    # summary on median
    common = [c for c in OLD41]
    L.append(f"41 檔一年報酬中位數：舊 {pct(st.median([float(OLD41[c]['ret_1y']) for c in common]))}，新還原 {pct(st.median([BY[c]['ret_1y'] for c in common]))}；"
             f"150 檔中位數 {pct(st.median(vals(rows, 'ret_1y')))}")
    open(os.path.join(OUT, 'a_old41.md'), 'w', encoding='utf-8').write('\n'.join(L))


def design_checks():
    """Checks tied to docs/2026-10-22-agent-design.md §6.2-6.4, using 1y realized betas (not forecasts)."""
    ai = [r for r in rows if r['ai_exposure'] in ('核心', '相關') and r['code'] != '2330']
    non = [r for r in rows if r['ai_exposure'] == '無']
    defn = [r for r in rows if r['theme'] in ('金融', '電信')]
    odm = [r for r in rows if r['theme'] == 'AI伺服器/ODM/PC/機構']
    b = lambda rs: st.median(vals(rs, 'beta_1y'))
    bt = BY['2330']['beta_1y']
    L = ['## 設計文件檢查', '',
         f"- 一年 beta 中位數：台積電 {bt:.2f}；AI 核心＋相關（不含台積電，89 檔）{b(ai):.2f}；AI 無 {b(non):.2f}；金融＋電信 {b(defn):.2f}；AI 伺服器／ODM {b(odm):.2f}"]
    L += ['', '用一年實現 beta 的中位數反推：要達到設計 §6.2 的 beta 目標中點，「其他 AI」（台積電以外的 AI 核心＋相關）需要多少權重。非 AI 部位假設放金融＋電信（beta 中位數見上）。', '',
          '| 盤勢 | 台積電 | 現金 | 目標 beta（中點） | 需要的其他 AI 權重 | 隱含 AI 合計（含台積電） | 設計的 AI 下限 | 可行嗎 |', '|---|---|---|---|---|---|---|---|']
    for lab, t, cash, tgt, floor in (('偏多', .165, .02, 1.3, .80), ('中性', .20, .035, 1.1, .70), ('偏空', .23, .115, 0.9, .575)):
        x = (tgt - t * bt - (1 - t - cash) * b(defn)) / (b(ai) - b(defn))
        room = 1 - t - cash
        ok = '可以' if x <= room else f'不行：最多只能放 {room * 100:.0f}%；其他 AI 的 beta 要提高到 {(tgt - t * bt) / room:.2f}'
        L.append(f"| {lab} | {t * 100:.1f}% | {cash * 100:.1f}% | {tgt} | {x * 100:.0f}% | {(x + t) * 100:.0f}% | ≥{floor * 100:.0f}% | {ok} |")
    L.append('')
    # MA60 filter of the design momentum factor
    aiall = [r for r in rows if r['ai_exposure'] in ('核心', '相關')]
    above = [r for r in aiall if (r.get('px_vs_ma60') or -1) > 0]
    L.append(f"- 設計動能因子要求「股價在 60 日均線之上」：10/22 AI 核心＋相關 90 檔中有 {len(above)} 檔符合；全部 150 檔是 {sum(1 for r in rows if (r.get('px_vs_ma60') or -1) > 0)} 檔")
    i = T
    sig = {r['code']: signals(r['code'], i) for r in rows}
    xs = [(sig[c]['mom_design'], sig[c]['beta_120d']) for c in sig if sig[c]['mom_design'] is not None and sig[c]['beta_120d'] is not None]
    L.append(f"- 10/22 設計動能 與 120 日 beta 的截面 rank 相關：{spearman([a for a, _ in xs], [b_ for _, b_ in xs]):+.2f}")
    liq = sorted([r for r in rows if (r['adv20_ntd_m'] or 0) < 100], key=lambda r: r['adv20_ntd_m'])
    L.append('- 20 日均成交金額 < 1 億元：' + '、'.join(f"{r['name']} {r['adv20_ntd_m']:.0f} 百萬" for r in liq)
             + f"；設計的尾端部位 0.8–1.5%（800 萬–1,500 萬元）在這幾檔相當於 {min(8 / max(r['adv20_ntd_m'], .01) for r in liq) * 100:.0f}%–{max(15 / max(r['adv20_ntd_m'], .01) for r in liq) * 100:.0f}% 的日均成交金額")
    open(os.path.join(OUT, 'a_design.md'), 'w', encoding='utf-8').write('\n'.join(L))


if __name__ == '__main__':
    design_checks()
    summary()
    groups()
    windows()
    snapshot()
    detail()
    old41()
    ic()
    print('done')
