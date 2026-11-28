"""The daily and weekly reviews (design §5.8): what each of the last five settled trade days did, computed by the
program from the DataPacks (NAV, holdings and closes before and after the day), that day's official quotes (VWAP =
traded value ÷ volume, the platform's fill price) and the D-Plans the runs kept; and each contest week (Monday to
Friday) summed up once its Friday is settled. They go into the packet as facts about our own record; Claude never
writes a reflection of its own, since short daily reflections made LLM traders worse."""
import json
import math
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from agent.dplan.templates import REGIME_ZH
from agent.ingest.datapack import DataPack, load_datapack
from agent.ingest.quotes import (DailyQuote, parse_tpex_daily_close, parse_tpex_web, parse_twse_stock_day_all,
                                 parse_twse_web)

RECENT = 5
QUOTE_KEYS = (("twse.stock_day_all", (parse_twse_stock_day_all, parse_twse_web)),
              ("tpex.daily_close", (parse_tpex_daily_close, parse_tpex_web)))
HEAD = "每日檢討（程式依資料包與當天成交均價計算{}；一兩天的盈虧大多是運氣，同一個問題連續出現才值得改變做法）："
BETA_NOTE = "；超額拆成 beta 貢獻（組合 beta 減 1 再乘加權）和選股（其餘，含成本與現金）"
GROUP_NOTE = ("；AI 股等權是 AI 股當天漲跌的平均，相對它的超額依族群拆成族群配置（含現金，台積電單獨一組）和族群內選股，"
              "其他是成本與盤中買賣")
WEEK_HEAD = "每週檢討（週一到週五合計，週五結算後才有；一週的盈虧仍有不少運氣，連續幾週都出現的問題才值得改變做法）："
VERSION_ZH = {"llm": "LLM 版", "program": "程式版", "hold": "續抱版"}
US_WEEK = (("^SOX", "費半"), ("^IXIC", "那斯達克"), ("TSM", "台積電 ADR"))
GROUP_ZH = {"student": "學生組", "society": "社會組"}
RANK_HOW = {"near": "接近門檻，維持原策略", "lag": "明顯落後，進入落後模式", "lead": "領先有餘裕，進入領先模式"}


@dataclass(frozen=True)
class DayReview:
    day: date
    nav_ret: float                                # the platform's NAV, end of the day over its start
    taiex_ret: float | None
    regime: str | None                            # the regime of the version that stood
    suggested: str | None
    version: str                                  # program or llm
    vs_program: float | None                      # NTD the version that stood made over the program version
    drivers: tuple[tuple[str, float], ...]        # the names behind vs_program, VWAP to close
    best: tuple[tuple[str, float], ...]           # holdings' P&L in NTD, the best two
    worst: tuple[tuple[str, float], ...]          # the worst two
    pnl: tuple[tuple[str, float], ...] = ()       # every holding's P&L in NTD, best first (the weekly sums)
    beta: float | None = None                     # the book's beta, the mean of its start and its end
    ai_ret: float | None = None                   # the AI stocks' equal-weight return on the day
    alloc: float | None = None                    # against it, by group: allocation (cash included)
    select: float | None = None                   # and selection within the groups
    groups: tuple[tuple[str, float, float], ...] = ()     # (group, allocation, selection); cash is 現金


@dataclass(frozen=True)
class WeekReview:
    number: int                                   # the contest week, from 1
    first: date
    last: date
    days: int
    nav_ret: float                                # the days' NAV returns compounded
    taiex_ret: float | None
    regimes: tuple[tuple[str, int], ...]          # regime used → days, most days first
    versions: tuple[tuple[str, int], ...]         # version that stood → days, most days first
    vs_program: float | None                      # NTD over the program version, summed over the compared days
    won: int                                      # compared days the version that stood made more,
    lost: int                                     # less,
    tied: int                                     # or the same as the program version
    uncompared: int                               # days the LLM version stood without a comparison
    best: tuple[tuple[str, float], ...]           # holdings' P&L over the week, the best two
    worst: tuple[tuple[str, float], ...]
    beta: float | None = None                     # the days' betas averaged, None when a day has none
    beta_ret: float | None = None                 # 1 + beta × TAIEX compounded over the days, minus 1
    ai_ret: float | None = None                   # the AI equal weight compounded; None when a day has no split
    alloc: float | None = None                    # the days' allocation summed
    select: float | None = None                   # the days' selection summed
    groups: tuple[tuple[str, float, float], ...] = ()     # each group's allocation and selection summed


def _parse(path: Path, day: date, parsers) -> dict[str, DailyQuote]:
    try:
        body = path.read_bytes()
    except OSError:
        return {}
    for parse in parsers:
        try:
            got = parse(body, day)
        except Exception:                     # the other format, or a snapshot of another day
            continue
        if got:
            return got
    return {}


def _index(store: Path) -> list[dict]:
    index = Path(store) / "index.jsonl"
    if not index.exists():
        return []
    return [json.loads(x) for x in index.read_text(encoding="utf-8").splitlines() if x.strip()]


def day_quotes(store: Path, day: date, rows: list[dict] | None = None) -> dict[str, DailyQuote]:
    """The day's official quotes kept in the snapshot store, both markets, from the newest readable fetch of each;
    `rows`: the store's index, read once for many days."""
    rows = _index(store) if rows is None else rows
    out: dict[str, DailyQuote] = {}
    for key, parsers in QUOTE_KEYS:
        for r in sorted((r for r in rows if r["key"] == key and str(r["content_as_of"])[:10] == day.isoformat()),
                        key=lambda r: r["fetched_at"], reverse=True):
            if got := _parse(Path(store) / r["path"], day, parsers):
                out |= {c: q for c, q in got.items() if c not in out}
                break
    return out


def _orders(path) -> list[tuple[str, str, int]] | None:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return [(str(o["ticker"]), str(o["side"]).upper(), int(o["shares"])) for o in d.get("orders") or []]
    except (OSError, TypeError, ValueError, KeyError):
        return None


def _apply(shares: dict[str, int], cash: float, orders, vwap: dict[str, float], fee: float,
           tax: float) -> tuple[dict[str, int], float] | None:
    """The book after the orders, each filled at the day's VWAP; None when a VWAP is missing."""
    sh = dict(shares)
    for c, side, n in orders:
        if c not in vwap:
            return None
        v = n * vwap[c]
        if side == "BUY":
            sh[c], cash = sh.get(c, 0) + n, cash - v * (1 + fee)
        else:
            sh[c], cash = sh.get(c, 0) - n, cash + v * (1 - fee - tax)
    return sh, cash


def _versus(start: DataPack, program, stood, vwap: dict[str, float], close: dict[str, float], fee: float,
            tax: float) -> tuple[float, tuple[tuple[str, float], ...]] | None:
    """(NTD the version that stood made over the program version from the same start, the names behind it)."""
    p = _apply(start.tradable_shares, start.account.cash, program, vwap, fee, tax)
    s = _apply(start.tradable_shares, start.account.cash, stood, vwap, fee, tax)
    if p is None or s is None:
        return None
    (sp, cp), (ss, cs) = p, s
    held = {c for c in set(sp) | set(ss) if sp.get(c, 0) or ss.get(c, 0)}
    if not held <= set(close):
        return None
    diff = {c: ss.get(c, 0) - sp.get(c, 0) for c in sorted(held)}
    drivers = sorted(((c, d * (close[c] - vwap[c])) for c, d in diff.items() if d), key=lambda x: -abs(x[1]))
    gain = cs - cp + sum(d * close[c] for c, d in diff.items())
    return gain, tuple(drivers[:2])


def _pnl(start: DataPack, end: DataPack, vwap: dict[str, float], close: dict[str, float]) -> dict[str, float]:
    """Each holding's P&L over the day: its end value − its start value − what the shares bought cost at VWAP."""
    s0, s1, p0 = start.tradable_shares, end.tradable_shares, start.prices_from_pack
    out = {}
    for c in sorted(set(s0) | set(s1)):
        n0, n1 = s0.get(c, 0), s1.get(c, 0)
        px = close.get(c)
        fill = vwap.get(c, px)
        if (n1 and px is None) or (n0 and c not in p0) or (n1 != n0 and fill is None):
            continue
        out[c] = n1 * (px or 0.0) - n0 * p0.get(c, 0.0) - (n1 - n0) * (fill or 0.0)
    return out


def _book_beta(pack: DataPack, betas: dict[str, float]) -> float:
    """The holdings at the pack's closes over AUM, each at its beta (1 when it has none); cash counts as 0."""
    px = pack.prices_from_pack
    return sum(n * px.get(c, 0.0) * betas.get(c, 1.0) for c, n in pack.tradable_shares.items()) / pack.account.aum


def _taiex_ret(panel: pd.DataFrame, day: date) -> float | None:
    if "TAIEX" not in panel.columns:
        return None
    s = panel["TAIEX"].dropna()
    before = s[[d < day for d in s.index]]
    return float(s[day] / before.iloc[-1] - 1) if day in s.index and len(before) else None


def _group_split(start: DataPack, end: DataPack, pnl: dict[str, float], q: dict[str, DailyQuote],
                 close: dict[str, float], groups: dict[str, str], bench: set[str]
                 ) -> tuple[float, float, float, tuple[tuple[str, float, float], ...]] | None:
    """Against the equal weight of `bench` (the AI stocks), per group: allocation, (our weight − its weight) × (the
    group's equal-weight return − the benchmark's), and selection, what our names made − our weight × the group's
    return; cash is allocation at 0. Allocation and selection add up to the holdings' P&L over AUM minus the
    benchmark. Weights are the mean of the day's start and end, as for the beta. A group outside the benchmark (a
    defensive one) takes its own stocks' mean. None when most benchmark stocks have no day return."""
    ret = {c: x.close / (x.close - x.change) - 1 for c, x in q.items()
           if x.close and x.change is not None and x.close - x.change > 0}
    have = sorted(c for c in bench if c in ret)
    if len(have) < 0.8 * len(bench):
        return None
    rb = sum(ret[c] for c in have) / len(have)
    members: dict[str, list[str]] = {}
    for c in have:
        members.setdefault(groups.get(c, "其他"), []).append(c)
    W = {g: len(cs) / len(have) for g, cs in members.items()}
    rg = {g: sum(ret[c] for c in cs) / len(cs) for g, cs in members.items()}
    s0, s1, p0 = start.tradable_shares, end.tradable_shares, start.prices_from_pack
    a0, a1 = start.account.aum, end.account.aum
    w: dict[str, float] = {}
    made: dict[str, float] = {}
    for c in sorted(set(s0) | set(s1)):
        g = groups.get(c, "其他")
        w[g] = w.get(g, 0.0) + (s0.get(c, 0) * p0.get(c, 0.0) / a0 + s1.get(c, 0) * close.get(c, 0.0) / a1) / 2
        made[g] = made.get(g, 0.0) + pnl.get(c, 0.0) / a0
    for g in w.keys() - rg.keys():
        own = [c for c, x in groups.items() if x == g and c in ret]
        rg[g] = sum(ret[c] for c in own) / len(own) if own else rb
    out = [(g, (w.get(g, 0.0) - W.get(g, 0.0)) * (rg[g] - rb), made.get(g, 0.0) - w.get(g, 0.0) * rg[g])
           for g in sorted(W.keys() | w.keys())]
    out.append(("現金", -(1 - sum(w.values())) * rb, 0.0))
    return rb, sum(x[1] for x in out), sum(x[2] for x in out), tuple(out)


def _review(day: date, start: DataPack, end: DataPack, rec: dict, store: Path, rows: list[dict], runs_dir: Path,
            panel: pd.DataFrame, fee: float, tax: float, betas: dict[str, float] | None,
            groups: dict[str, str] | None = None, bench: set[str] | None = None) -> DayReview:
    q = day_quotes(store, day, rows)
    vwap = {c: x.value / x.volume for c, x in q.items() if x.volume and x.value}
    close = {c: x.close for c, x in q.items() if x.close} | end.prices_from_pack
    versus = None
    if rec.get("version") == "llm":
        stood = Path(rec.get("dplan") or "")
        # The program version sits in the same day's prelim folder as the version that stood: found from there, a
        # dry run (whose runs folder holds none of the earlier days) reviews the days the way the real run does.
        day_dir = next((p for p in stood.parents if p.name == str(day)), Path(runs_dir) / str(day))
        program = next(iter(sorted((day_dir / "prelim").glob("D-Plan_*.json"))), None)
        a, b = _orders(program) if program else None, _orders(stood)
        if a is not None and b is not None:
            versus = _versus(start, a, b, vwap, close, fee, tax)
    pnl = _pnl(start, end, vwap, close)
    ranked = sorted(pnl.items(), key=lambda x: -x[1])
    # the day's trades fill at VWAP, about halfway through it, so the book stood half the day as it started
    beta = (_book_beta(start, betas) + _book_beta(end, betas)) / 2 if betas else None
    split = _group_split(start, end, pnl, q, close, groups, bench) if groups and bench else None
    return DayReview(day, end.account.aum / start.account.aum - 1, _taiex_ret(panel, day), rec.get("regime_used"),
                     rec.get("regime_suggested"), str(rec.get("version") or "program"),
                     versus[0] if versus else None, versus[1] if versus else (),
                     *_ends(ranked), tuple(ranked), beta, *(split or (None, None, None, ())))


def _ends(ranked: list[tuple[str, float]]) -> tuple[tuple[tuple[str, float], ...], tuple[tuple[str, float], ...]]:
    """(the best two, the worst two) of P&L ranked best first, leaving out the ones that came to nothing."""
    return (tuple((c, v) for c, v in ranked if v > 0.5)[:2],
            tuple((c, v) for c, v in reversed(ranked) if v < -0.5)[:2])


def review_days(journal: list[dict], packs: list[DataPack], store: Path, runs_dir: Path, panel: pd.DataFrame,
                rules: dict, n: int | None = RECENT, betas: dict[str, float] | None = None,
                groups: dict[str, str] | None = None, bench: set[str] | None = None) -> list[DayReview]:
    """The last `n` (None: all) trade days whose settlement is out (a pack for the day and the pack dated after it),
    oldest first, each under the version that stood: the day's last successful run. `betas`: each stock's beta,
    today's for every day (they move slowly), to split the excess return; None leaves it whole. `groups` (code →
    group) and `bench` (the AI stocks) split the return against the AI equal weight by group."""
    by_trade, by_asof = {}, {}
    for p in sorted((p for p in packs if p.settled), key=lambda p: p.generated_at):
        by_trade[p.trade_date] = p
        if p.as_of_date:
            by_asof[p.as_of_date] = p
    stood = {str(r["trade_date"]): r for r in journal
             if r.get("status") == "ok" and r.get("mode") in ("prelim", "final")}
    days = [d for d in sorted(by_trade) if d in by_asof and str(d) in stood]
    days = days[-n:] if n else days
    fee, tax = float(rules["fee_rate"]), float(rules["sell_tax_rate"])
    rows = _index(store)
    return [_review(d, by_trade[d], by_asof[d], stood[str(d)], store, rows, runs_dir, panel, fee, tax, betas, groups,
                    bench) for d in days]


def review_weeks(reviews: list[DayReview], trading_days: list[date]) -> tuple[list[WeekReview], list[str]]:
    """Each contest week (Monday to Friday, by the trading calendar) whose last trade day is reviewed, oldest first;
    a week missing a day's review gets a note instead, since its sums would come up short."""
    by_day = {r.day: r for r in reviews}
    weeks: dict[tuple[int, int], list[date]] = {}
    for d in sorted(trading_days):
        weeks.setdefault(d.isocalendar()[:2], []).append(d)
    out, notes = [], []
    for number, days in enumerate(weeks.values(), 1):
        if days[-1] not in by_day:
            continue                                  # the week is not over, or its Friday not settled yet
        missing = [d for d in days if d not in by_day]
        if missing:
            notes.append(f"第 {number} 週缺 {len(missing)} 天的檢討（{'、'.join(f'{d:%m/%d}' for d in missing)}），沒有算週檢討")
            continue
        rs = [by_day[d] for d in days]
        compared = [r for r in rs if r.version == "llm" and r.vs_program is not None]
        tied = [r for r in compared if not r.drivers and abs(r.vs_program) < 50]
        won = [r for r in compared if r not in tied and r.vs_program >= 0]
        pnl: Counter = Counter()
        for r in rs:
            pnl.update(dict(r.pnl))
        taiex = [r.taiex_ret for r in rs]
        split = None not in taiex and all(r.beta is not None for r in rs)
        by_group = all(r.ai_ret is not None for r in rs)
        fx: dict[str, tuple[float, float]] = {}
        for r in rs if by_group else ():
            for g, a, s_ in r.groups:
                fa, fs = fx.get(g, (0.0, 0.0))
                fx[g] = (fa + a, fs + s_)
        out.append(WeekReview(number, days[0], days[-1], len(days), math.prod(1 + r.nav_ret for r in rs) - 1,
                              None if None in taiex else math.prod(1 + x for x in taiex) - 1,
                              tuple(Counter(r.regime for r in rs if r.regime).most_common()),
                              tuple(Counter(r.version for r in rs).most_common()),
                              sum(r.vs_program for r in compared) if compared else None,
                              len(won), len(compared) - len(won) - len(tied), len(tied),
                              sum(1 for r in rs if r.version == "llm" and r.vs_program is None),
                              *_ends(sorted(pnl.items(), key=lambda x: -x[1])),
                              sum(r.beta for r in rs) / len(rs) if split else None,
                              math.prod(1 + r.beta * r.taiex_ret for r in rs) - 1 if split else None,
                              math.prod(1 + r.ai_ret for r in rs) - 1 if by_group else None,
                              sum(r.alloc for r in rs) if by_group else None,
                              sum(r.select for r in rs) if by_group else None,
                              tuple((g, a, s_) for g, (a, s_) in fx.items())))
    return out, notes


def _names(items: tuple[tuple[str, float], ...], names: dict[str, str]) -> str:
    return "、".join(f"{c} {names[c]} {v / 1e4:+,.1f} 萬" if c in names else f"{c} {v / 1e4:+,.1f} 萬" for c, v in items)


def _excess(nav: float, taiex: float, beta: float | None, beta_ret: float | None) -> str:
    """'，加權 …（超額 …）', the excess split into the part the book's beta made (beta_ret − TAIEX, where beta_ret is
    what the beta alone would have made) and the rest when the beta is known."""
    split = f"：beta {beta:.2f} 貢獻 {(beta_ret - taiex) * 100:+.2f}、選股 {(nav - beta_ret) * 100:+.2f}" \
        if beta is not None and beta_ret is not None else ""
    return f"，加權 {taiex:+.2%}（超額 {(nav - taiex) * 100:+.2f} 個百分點{split}）"


def _vs_ai(nav: float, ai: float, alloc: float, select: float, groups: tuple[tuple[str, float, float], ...],
           summed: str = "") -> str:
    """'相對 AI 股等權（…）超額 …：族群配置 …、族群內選股 …、其他 …', then the group that cost the most and the one that
    helped the most (allocation and selection together)."""
    fx = [(g, a + s) for g, a, s in groups]
    ends = []
    if fx and (worst := min(fx, key=lambda x: x[1]))[1] < 0:
        ends.append(f"最拖累 {worst[0]} {worst[1] * 100:+.2f}")
    if fx and (best := max(fx, key=lambda x: x[1]))[1] > 0:
        ends.append(f"最有幫助 {best[0]} {best[1] * 100:+.2f}")
    return (f"相對 AI 股等權（{ai:+.2%}）超額 {(nav - ai) * 100:+.2f}：族群配置 {alloc * 100:+.2f}、"
            f"族群內選股 {select * 100:+.2f}、其他 {(nav - ai - alloc - select) * 100:+.2f}{summed}"
            + (f"，{'、'.join(ends)}" if ends else ""))


def _line(r: DayReview, names: dict[str, str]) -> str:
    head = f"淨值 {r.nav_ret:+.2%}"
    if r.taiex_ret is not None:
        head += _excess(r.nav_ret, r.taiex_ret, r.beta, None if r.beta is None else r.beta * r.taiex_ret)
    parts = [head]
    if r.ai_ret is not None:
        parts.append(_vs_ai(r.nav_ret, r.ai_ret, r.alloc, r.select, r.groups))
    if r.regime in REGIME_ZH:
        parts.append(f"盤勢{REGIME_ZH[r.regime]}" + (f"（程式建議{REGIME_ZH[r.suggested]}）"
                                                    if r.suggested in REGIME_ZH and r.suggested != r.regime else ""))
    if r.version != "llm":
        parts.append("送出續抱版" if r.version == "hold" else "送出程式版")
    elif r.vs_program is None:
        parts.append("送出 LLM 版（缺當天均價或交易書，沒有和程式版比較）")
    elif not r.drivers and abs(r.vs_program) < 50:
        parts.append("送出 LLM 版，結果和程式版相同")
    else:
        why = f"（{_names(r.drivers, names)}）" if r.drivers else ""
        parts.append(f"送出 LLM 版，比程式版{'多' if r.vs_program >= 0 else '少'}賺 {abs(r.vs_program) / 1e4:,.1f} 萬元{why}")
    if r.best:
        parts.append(f"賺最多 {_names(r.best, names)}")
    if r.worst:
        parts.append(f"賠最多 {_names(r.worst, names)}")
    return f"- {r.day:%m/%d}：" + "；".join(parts)


def review_text(reviews: list[DayReview], names: dict[str, str], max_chars: int = 1800) -> str:
    """Fixed wording, the newest days kept when the text runs over `max_chars`."""
    if not reviews:
        return "每日檢討：還沒有結算完成的交易日。"
    head = HEAD.format(BETA_NOTE if any(r.beta is not None and r.taiex_ret is not None for r in reviews) else "")
    if any(r.ai_ret is not None for r in reviews):
        head = head[:-1] + GROUP_NOTE + "："
    lines = [_line(r, names) for r in reviews]
    while len(lines) > 1 and len("\n".join([head] + lines)) > max_chars:
        lines.pop(0)
    return "\n".join([head] + lines)


def _week_line(w: WeekReview, names: dict[str, str]) -> str:
    head = f"淨值 {w.nav_ret:+.2%}"
    if w.taiex_ret is not None:
        head += _excess(w.nav_ret, w.taiex_ret, w.beta, w.beta_ret)
    parts = [head]
    if w.ai_ret is not None:
        parts.append(_vs_ai(w.nav_ret, w.ai_ret, w.alloc, w.select, w.groups, "（逐日加總）"))
    if w.regimes:
        parts.append("盤勢" + "、".join(f"{REGIME_ZH.get(r, r)} {n} 天" for r, n in w.regimes))
    parts.append("送出 " + "、".join(f"{VERSION_ZH.get(v, v)} {n} 天" for v, n in w.versions))
    if w.vs_program is not None:
        tally = f"多賺 {w.won} 天、少賺 {w.lost} 天" + (f"、相同 {w.tied} 天" if w.tied else "")
        parts.append(f"LLM 版和程式版比了 {w.won + w.lost + w.tied} 天（{tally}），"
                     f"合計{'多' if w.vs_program >= 0 else '少'}賺 {abs(w.vs_program) / 1e4:,.1f} 萬元")
    if w.uncompared:
        parts.append(f"LLM 版有 {w.uncompared} 天缺當天均價或交易書，沒有和程式版比較")
    if w.best:
        parts.append(f"本週賺最多 {_names(w.best, names)}")
    if w.worst:
        parts.append(f"賠最多 {_names(w.worst, names)}")
    return f"- 第 {w.number} 週 {w.first:%m/%d}–{w.last:%m/%d}（{w.days} 個交易日）：" + "；".join(parts)


def week_text(weeks: list[WeekReview], notes: list[str], names: dict[str, str], max_chars: int = 1600) -> str:
    """Fixed wording, the newest weeks kept when the text runs over `max_chars` (the contest's four full weeks fit)."""
    if not weeks and not notes:
        return "每週檢討：還沒有結算完成的一週（週五結算後才有）。"
    lines = [_week_line(w, names) for w in weeks] + [f"- {n}" for n in notes]
    while len(lines) > 1 and len("\n".join([WEEK_HEAD] + lines)) > max_chars:
        lines.pop(0)
    return "\n".join([WEEK_HEAD] + lines)


def rank_line(rank, board: dict | None, trade_date: date, cut: int = 6) -> str:
    """Where the board puts us against our group's `cut`-th place (cum_return is in %), and what the rank rule makes
    of `rank`, the state computed for `trade_date`."""
    me = ((board or {}).get("context") or {}).get("team") or {}
    rows = [r for r in (board or {}).get("results") or [] if isinstance(r, dict)]
    ours = next((r for r in rows if r.get("team") == me.get("name") and r.get("cum_return") is not None), None)
    if ours is None:
        where = "- 名次：排行榜讀不到"
    else:
        group, us, meta = ours.get("group") or me.get("group"), float(ours["cum_return"]), board.get("meta") or {}
        cums = sorted((float(r["cum_return"]) for r in rows if r.get("group") == group and r.get("cum_return") is not None),
                      reverse=True)
        when = f"（{date.fromisoformat(str(meta['date'])):%m/%d} 收盤）" if meta.get("date") else ""
        where = (f"- 名次{when}：{GROUP_ZH.get(group, group)}第 {ours.get('group_rank')} 名／"
                 f"{(meta.get('groups') or {}).get(group, len(cums))} 隊，我們 {us:+.2f}%")
        if len(cums) >= cut:
            gap = cums[cut - 1] - us
            where += f"，第 {cut} 名 {cums[cut - 1]:+.2f}%，" + (f"差 {gap:.2f} 個百分點" if gap >= 0 else f"領先 {-gap:.2f} 個百分點")
    if rank.mode == "off":
        rule = "名次規則還沒啟用"
    elif rank.z is None:
        rule = f"名次規則：{rank.note}"
    else:
        target = f"（預估最後的第 6 名要再贏 {rank.need:.1%}）" if getattr(rank, "need", None) is not None else ""
        rule = f"照現行名次規則，{trade_date:%m/%d} 那天 z {rank.z:+.2f}{target}：{RANK_HOW[rank.mode]}"
    return f"{where}；{rule}"


def us_week_line(series: dict) -> str:
    """Each US index's week (its last close over the last close a week or more before) and its last day."""
    parts = []
    for sym, label in US_WEEK:
        s = series.get(sym)
        if s is None or len(s.dates) < 2:
            continue
        last = s.dates[-1]
        day = f"{last:%m/%d} {s.close[-1] / s.close[-2] - 1:+.2%}"
        base = [c for d, c in zip(s.dates, s.close) if d <= last - timedelta(days=7)]
        name = label + (" " if label[-1].isascii() else "")
        parts.append(f"{name}本週 {s.close[-1] / base[-1] - 1:+.2%}（{day}）" if base else f"{label} {day}（本週缺資料）")
    return "- 美股：" + ("、".join(parts) if parts else "這次抓不到資料")


def save_review(text: str, runs_dir: Path, trade_date: date, asof: date, weekly: bool = False) -> Path | None:
    """The review as a file the user can open, runs/reviews/<last settled day>.md, or <day>-week.md for the Saturday
    review, a file of its own so the Sunday evening run does not replace it; a disk error leaves the run alone."""
    path = Path(runs_dir) / "reviews" / f"{asof}{'-week' if weekly else ''}.md"
    head = f"# 週檢討（截至 {asof:%m/%d}，週六清晨產生，含週五美股收盤）" if weekly else \
        f"# 檢討（截至 {asof:%m/%d}，{trade_date:%m/%d} 交易日的晚上那輪產生）"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{head}\n\n{text}\n", encoding="utf-8")
    except OSError:
        return None
    return path


def review_notices(text: str, path: Path | None, asof: date) -> list[tuple[str, str, str]]:
    """(title, message, level) for the notifications: the daily review newest day first, since a toast shows only the
    start, then the file; the weekly review once a week is complete."""
    daily, _, weekly = text.partition("\n\n")
    lines = [x for x in daily.splitlines() if x.startswith("- ")]
    message = "\n".join(reversed(lines)) if lines else daily.strip()
    if path is not None:
        message += f"\n檔案：{path}"
    out = [(f"每日檢討（截至 {asof:%m/%d}）", message, "warning" if "沒有算出來" in daily else "info")]
    if week := [x for x in weekly.splitlines() if x.startswith("- ")]:
        out.append(("每週檢討", "\n".join(week), "info"))
    return out


def load_packs(inbox: Path) -> list[DataPack]:
    out = []
    for p in sorted(Path(inbox).glob("DataPack_*.json")):
        try:
            out.append(load_datapack(p))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def daily_review(day, paths, n: int = RECENT) -> str:
    """The daily review of the last `n` days, then the weekly review, for the packet's memory section; a failure
    leaves a note instead of stopping the run."""
    try:
        betas = {c: f.beta for c, f in day.feats.items() if f.beta is not None}
        tsmc = day.strategy["tsmc_code"]            # the anchor, held far above its 1/90: a group of its own
        groups = {c: s.name if c == tsmc else s.theme_group for c, s in day.universe.items()}
        reviews = review_days(day.journal, load_packs(paths.inbox_dir) + [day.dp], paths.snapshots_dir,
                              paths.runs_dir, day.panel, day.rules, None, betas=betas, groups=groups,
                              bench={c for c, s in day.universe.items() if s.is_ai})
        names = {c: s.name for c, s in day.universe.items()}
        daily = review_text(reviews[-n:], names)
    except Exception as e:
        return f"每日檢討：這次沒有算出來（{type(e).__name__}）。"
    try:
        weekly = week_text(*review_weeks(reviews, [date.fromisoformat(str(d)) for d in day.rules["trading_days"]]),
                           names)
    except Exception as e:
        weekly = f"每週檢討：這次沒有算出來（{type(e).__name__}）。"
    return daily + "\n\n" + weekly
