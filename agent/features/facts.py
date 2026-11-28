"""Facts (D-Plan observations) and sources built from snapshots and features (design §5.2, §5.5)."""
import math
from datetime import date, datetime, time, timedelta

from agent.dplan.model import Fact, SourceRef
from agent.features.factors import StockFeatures
from agent.ingest.calls import Call
from agent.ingest.datapack import DataPack
from agent.ingest.intl import IntlQuote, intl_key
from agent.ingest.market import MarketDay
from agent.ingest.notices import Notice
from agent.ingest.snapshots import Snapshot
from agent.ingest.taifex import FuturesNight
from agent.timeutil import TPE
from agent.universe import StockInfo

NAMES = {"twse.stock_day_all": "證交所上市個股日成交", "tpex.daily_close": "櫃買中心上櫃收盤行情",
         "twse.t86": "證交所三大法人買賣超（T86）", "tpex.insti": "櫃買中心三大法人買賣明細",
         "twse.fmtqik": "證交所每日市場成交資訊（加權指數）", "twse.mi_index": "證交所大盤統計（漲跌家數）",
         "twse.bfi82u": "證交所三大法人買賣金額統計", "tpex.index": "櫃買指數", "taifex.daily_fut": "期交所期貨每日行情",
         "taifex.mis_quotes": "期交所行情資訊網（台指期夜盤）",
         "vendor.yahoo_intl": "Yahoo Finance 國際行情", "vendor.yahoo_ext": "Yahoo Finance 美股盤後行情",
         "mops.revenue": "公開資訊觀測站每月營收彙總表",
         "twse.bwibbu": "證交所本益比", "tpex.pe": "櫃買中心本益比",
         "mops.revenue.sii0": "公開資訊觀測站每月營收彙總表（上市）", "mops.revenue.sii1": "公開資訊觀測站每月營收彙總表（上市外國企業）",
         "mops.revenue.otc0": "公開資訊觀測站每月營收彙總表（上櫃）", "mops.revenue.otc1": "公開資訊觀測站每月營收彙總表（上櫃外國企業）",
         "mops.calls.sii": "公開資訊觀測站法人說明會一覽表（上市）", "mops.calls.otc": "公開資訊觀測站法人說明會一覽表（上櫃）",
         "twse.notice": "證交所公布注意股票", "twse.punish": "證交所公布處置股票", "tpex.warning": "櫃買中心公布注意股票",
         "tpex.disposal": "櫃買中心公布處置股票"}
STATEMENT_MAX = 500                  # the D-Plan schema's limit for an observation's statement


US_AI = {"NVDA": "輝達", "AMD": "超微", "AVGO": "博通", "MU": "美光", "DELL": "戴爾", "SMCI": "美超微",
         "VRT": "Vertiv", "ANET": "Arista"}
KOREA_MEMORY = {"005930.KS": ("三星電子", "samsung"), "000660.KS": ("SK 海力士", "skhynix")}
INTL_NAMES = {"SOX": "費城半導體指數", "TSM": "台積電 ADR", "IXIC": "那斯達克綜合指數", "TNX": "美國 10 年期公債殖利率",
              "BZ_F": "布蘭特原油期貨", "TWD_X": "美元兌新台幣", "EWT": "iShares MSCI 台灣 ETF", "VIX": "VIX 波動率指數",
              "NQ_F": "那斯達克 100 期貨"} | US_AI | {s: n for s, (n, _) in KOREA_MEMORY.items()}


def _values(**kw) -> dict[str, float]:
    return {k: round(float(v), 4) for k, v in kw.items() if v is not None and math.isfinite(v)}


def source_key(snapshot_key: str) -> str:
    """<authority>.<endpoint>; MOPS's revenue summary and call calendar keep their page, since each market has its own."""
    parts = snapshot_key.split(".")
    if parts[:2] == ["vendor", "yahoo_intl"]:          # one source per overseas quote; the panel's history is the same quote
        return ".".join(parts[:-1] if parts[-1] == "history" else parts)
    if parts[:2] == ["news", "google"]:                # one news search per stock
        return snapshot_key
    return ".".join(parts[:3] if parts[:2] in (["mops", "revenue"], ["mops", "calls"]) else parts[:2])


def source_name(key: str) -> str | None:
    if key.startswith("vendor.yahoo_intl."):
        sym = key.removeprefix("vendor.yahoo_intl.")
        return f"Yahoo Finance {INTL_NAMES.get(sym, sym)}"
    if key.startswith("news.google."):
        return f"Google 新聞搜尋（{key.removeprefix('news.google.')}）"
    return NAMES.get(key)


def revenue_source(info: StockInfo) -> str:
    return f"mops.revenue.{'sii' if info.market == 'twse' else 'otc'}{1 if 'KY' in info.name else 0}"


def build_sources(snaps: list[Snapshot], dp: DataPack, rules: dict) -> dict[str, SourceRef]:
    """One source per source_key, dated by its latest snapshot; plus the DataPack."""
    latest: dict[str, Snapshot] = {}
    for s in snaps:
        key = source_key(s.key)
        if key not in latest or s.content_as_of > latest[key].content_as_of:
            latest[key] = s
    out = {k: SourceRef(k, s.authority, s.url, s.content_as_of, source_name(k), s.fetched_at) for k, s in latest.items()}
    d = rules["datapack_source"]
    out["datapack"] = SourceRef("datapack", d["authority"], d["url"], dp.generated_at, d["name"])
    return out


def account_fact(dp: DataPack) -> Fact:
    a = dp.account
    return Fact("acct", ("datapack",), f"帳戶可交易淨值 {a.nav_tradable:,.0f} 元，現金比 {a.cash / a.nav_tradable:.2%}，"
                f"持股 {a.holdings_count} 檔（資料包）",
                _values(nav_tradable=a.nav_tradable, cash_ratio=a.cash / a.nav_tradable, holdings_count=a.holdings_count))


AFTER_HOURS_ZH = {"NVDA": "輝達", "TSM": "台積電 ADR"}


def after_hours_fact(quotes: dict, expected_us: date) -> Fact | None:
    """`mkt.us_ah`: the after-hours trades of the session the morning expects, against its close (11/14 review #2:
    the morning asks Claude again on them, so they need an observation and a source like every other trigger)."""
    q = {s: x for s, x in sorted(quotes.items()) if x.close_day == expected_us and x.close}
    if not q:
        return None
    parts = [f"{AFTER_HOURS_ZH.get(s, s)} {x.last / x.close - 1:+.2%}（美股收盤 {x.close:.2f} → {x.last:.2f}）"
             for s, x in q.items()]
    at = max(x.at for x in q.values())
    return Fact("mkt.us_ah", ("vendor.yahoo_ext",), f"美股盤後（到台灣時間 {at:%m/%d %H:%M}）：" + "；".join(parts),
                {f"{s.lower()}_ah_pct": round((x.last / x.close - 1) * 100, 4) for s, x in q.items()}, "us_after_hours")


def market_facts(m: MarketDay, intl: dict[str, IntlQuote], txf: FuturesNight | None,
                 src: dict[str, str]) -> dict[str, Fact]:
    def keys(*names):
        return tuple(dict.fromkeys(src[n] for n in names))

    def ikeys(symbols):
        return tuple(intl_key(s) for s in symbols)
    tw = f"加權指數 {m.day:%m/%d} 收 {m.taiex_close:,.2f}（{m.taiex_chg_pct:+.2%}），上市上漲 {m.up_count} 家、下跌 {m.down_count} 家"
    if m.otc_close:
        tw += f"；櫃買指數 {m.otc_close:,.2f}"
    out = {"mkt.tw": Fact("mkt.tw", keys("taiex", "breadth", *(("otc",) if m.otc_close else ())), tw,
                          _values(taiex_close=m.taiex_close, taiex_chg_pct=m.taiex_chg_pct * 100, up_count=m.up_count,
                                  down_count=m.down_count, otc_close=m.otc_close), "tw_market"),
           "mkt.flows": Fact("mkt.flows", keys("foreign"), f"外資及陸資（不含自營商）買賣超 {m.foreign_net_value / 1e8:,.1f} 億元",
                             _values(foreign_net_100m=m.foreign_net_value / 1e8), "flows")}
    us = {s: q for s, q in intl.items() if s in ("^SOX", "TSM", "^IXIC")}
    if us:
        label = {"^SOX": "費半", "TSM": "台積電 ADR", "^IXIC": "那斯達克"}
        out["mkt.us"] = Fact("mkt.us", ikeys(us), "；".join(f"{label[s]} {q.chg_pct:+.2%}（{q.day:%m/%d}）" for s, q in us.items()),
                             _values(**{f"{s.strip('^').lower()}_chg_pct": q.chg_pct * 100 for s, q in us.items()}), "us_overnight")
    rf = {s: q for s, q in intl.items() if s in ("^TNX", "BZ=F", "TWD=X")}
    if rf:
        label = {"^TNX": "美國 10 年期公債殖利率", "BZ=F": "布蘭特原油", "TWD=X": "美元兌新台幣"}
        names = {"^TNX": "us10y", "BZ=F": "brent", "TWD=X": "usdtwd"}
        out["mkt.rates_fx"] = Fact("mkt.rates_fx", ikeys(rf), "；".join(f"{label[s]} {q.close:,.3f}" for s, q in rf.items()),
                                   _values(**{names[s]: q.close for s, q in rf.items()}), "rates_fx")
    ai = {s: intl[s] for s in US_AI if s in intl}
    if ai:
        out["mkt.us_ai"] = Fact("mkt.us_ai", ikeys(ai), f"美股 AI 龍頭（{max(q.day for q in ai.values()):%m/%d}）："
                                + "、".join(f"{US_AI[s]} {q.chg_pct:+.2%}" for s, q in ai.items()),
                                _values(**{f"{s.lower()}_chg_pct": q.chg_pct * 100 for s, q in ai.items()}), "us_ai_leaders")
    kr = {s: intl[s] for s in KOREA_MEMORY if s in intl}
    if kr:
        out["mkt.korea"] = Fact("mkt.korea", ikeys(kr), f"韓國記憶體（{max(q.day for q in kr.values()):%m/%d}）："
                                + "、".join(f"{KOREA_MEMORY[s][0]} {q.chg_pct:+.2%}" for s, q in kr.items()),
                                _values(**{f"{KOREA_MEMORY[s][1]}_chg_pct": q.chg_pct * 100 for s, q in kr.items()}),
                                "korea_memory")
    risk, risk_syms = [], [s for s in ("^VIX", "NQ=F") if s in intl]
    if (v := intl.get("^VIX")) is not None:
        risk.append((f"VIX {v.close:.2f}（{v.chg_pct:+.1%}）", {"vix": v.close, "vix_chg_pct": v.chg_pct * 100}))
    if (nq := intl.get("NQ=F")) is not None:
        risk.append((f"那斯達克期貨 {nq.chg_pct:+.2%}", {"nq_chg_pct": nq.chg_pct * 100}))
    if risk:
        out["mkt.risk"] = Fact("mkt.risk", ikeys(risk_syms), "；".join(t for t, _ in risk),
                               _values(**{k: x for _, vals in risk for k, x in vals.items()}), "risk_sentiment")
    if txf:
        out["mkt.futures"] = Fact("mkt.futures", keys("futures"),
                                  f"台指期夜盤收 {txf.night_close:,.0f}，相對前一交易日 {txf.gap_pct:+.2%}",
                                  _values(txf_night_close=txf.night_close, gap_pct=txf.gap_pct * 100), "futures_night")
    return out


def regime_fact(raw: dict[str, float | None], asof: date, src: dict[str, str], available: set[str]) -> Fact | None:
    """The regime score's inputs (design §6.2) as one observation, each value cited to the feed its latest point
    comes from. A value whose feed is missing today is left out, since the panel would only hold an older one."""
    items = []
    if (g := raw.get("taiex_vs_ma20")) is not None:
        s = raw.get("ma20_slope")
        trend = "" if s is None else "，均線上揚" if s > 0 else "，均線下彎" if s < 0 else "，均線持平"
        items.append((src["taiex"], f"加權指數距 20 日均線 {g:+.2%}{trend}", {"taiex_vs_ma20_pct": g * 100, "ma20_slope": s}))
    if (r := raw.get("otc_5d")) is not None:
        items.append((src["otc"], f"櫃買指數 5 日 {r:+.2%}", {"otc_5d_pct": r * 100}))
    if (r := raw.get("sox_5d")) is not None:
        items.append((intl_key("^SOX"), f"費半 5 日 {r:+.2%}", {"sox_5d_pct": r * 100}))
    if (f5 := raw.get("foreign_5d")) is not None:
        items.append((src["foreign"], f"外資 5 日合計{'買超' if f5 >= 0 else '賣超'} {abs(f5) / 1e8:,.1f} 億元",
                      {"foreign_5d_100m": f5 / 1e8}))
    if (r := raw.get("twd_5d")) is not None:
        items.append((intl_key("TWD=X"), f"美元兌新台幣 5 日 {r:+.2%}", {"twd_5d_pct": r * 100}))
    if (b := raw.get("breadth_5d")) is not None:
        items.append((src["breadth"], f"上市近 5 日平均上漲家數占比 {b:.1%}", {"breadth_5d_pct": b * 100}))
    if (p := raw.get("vol20_pct")) is not None:
        items.append((src["taiex"], f"加權指數 20 日波動率位於近一年第 {p * 100:.0f} 百分位", {"vol20_pctile": p * 100}))
    items = [i for i in items if i[0] in available]
    if not items:
        return None
    return Fact("mkt.regime", tuple(dict.fromkeys(k for k, _, _ in items)),
                f"盤勢指標（截至 {asof:%m/%d}）：" + "；".join(t for _, t, _ in items),
                _values(**{k: v for *_, vals in items for k, v in vals.items()}), "regime_inputs")


def event_window(asof: date, trade_date: date, trading_days: list[date], ahead: int = 3) -> tuple[date, date]:
    """From the as-of day to `ahead` sessions after the trade date (the contest calendar; weekdays outside it)."""
    if trade_date in trading_days:
        i = trading_days.index(trade_date)
        return asof, trading_days[min(i + ahead, len(trading_days) - 1)]
    end, n = trade_date, 0
    while n < ahead:
        end += timedelta(days=1)
        n += end.weekday() < 5
    return asof, end


def closed_weekdays(asof: date, trade_date: date) -> set[date]:
    """Weekdays between the as-of day and the trade date: the market was shut (10/23 typhoon, 10/26 holiday)."""
    days = (asof + timedelta(days=k) for k in range(1, (trade_date - asof).days))
    return {d for d in days if d.weekday() < 5}


def _fit(prefix: str, groups: list[tuple[str, list[str]]]) -> str:
    """'<prefix>持股 a、b；短名單 c', cut to the schema's limit with the entries left out counted at the end."""
    items = [(g, x) for g, xs in groups for x in xs]
    for keep in range(len(items), -1, -1):
        shown = items[:keep]
        text = prefix + "；".join(f"{g} {'、'.join(x for h, x in shown if h == g)}" for g, _ in groups
                                 if any(h == g for h, _ in shown))
        if keep < len(items):
            text += f"（另有 {len(items) - keep} 家）"
        if len(text) <= STATEMENT_MAX:
            return text
    return prefix[:STATEMENT_MAX]


def _notice_text(n: Notice) -> str:
    return f"注意 {n.start:%m/%d}" if n.kind == "attention" else f"處置 {n.start:%m/%d}–{n.end:%m/%d}"


def event_facts(calls: list[Call], notices: dict[str, tuple[Notice, ...]], names: dict[str, str], held: set[str],
                listed: set[str], window: tuple[date, date], closed: set[date] = frozenset()) -> dict[str, Fact]:
    """`evt.calls`: single-day earnings calls of holdings and shortlisted names inside the window (roadshows span
    several days and are left out), marked when the market was shut that day (often postponed); `evt.notices`: those
    names on the exchanges' attention and disposition lists."""
    out = {}
    w0, w1 = window
    shown = sorted((c for c in calls if c.start == c.end and w0 <= c.start <= w1 and c.code in listed and c.code in names),
                   key=lambda c: (c.start, c.time or "99:99", c.code))
    if shown:
        def call(c: Call) -> str:
            return (f"{c.code} {names[c.code]} {c.start:%m/%d}" + (f" {c.time}" if c.time else "")
                    + ("（休市日）" if c.start in closed else ""))
        h, o = [call(c) for c in shown if c.code in held], [call(c) for c in shown if c.code not in held]
        out["evt.calls"] = Fact("evt.calls", tuple(sorted({c.source for c in shown})),
                                _fit(f"法說會（{w0:%m/%d}–{w1:%m/%d}）：", [("持股", h), ("短名單", o)]),
                                _values(held=len(h), shortlist=len(o)), "earnings_calls")
    on = {c: ns for c, ns in sorted(notices.items()) if c in listed and c in names}
    if on:
        def notice(c: str) -> str:
            return f"{c} {names[c]}（{'、'.join(_notice_text(n) for n in on[c])}）"
        h, o = [notice(c) for c in on if c in held], [notice(c) for c in on if c not in held]
        out["evt.notices"] = Fact("evt.notices", tuple(sorted({n.source for ns in on.values() for n in ns})),
                                  _fit("注意與處置股：", [("持股", h), ("短名單", o)]),
                                  _values(held=len(h), shortlist=len(o)), "exchange_notices")
    return out



WEEKDAYS = "一二三四五六日"


def asia_event_facts(cal: dict, window: tuple[date, date], now: datetime) -> tuple[dict[str, Fact], dict[str, SourceRef]]:
    """`evt.asia`: the config's Asia event calendar (Taiwan dates and times) inside the window, released ones marked,
    each entry its own source dated by when the calendar was checked. Dates only: the numbers are not fetched
    (KR/JP research 2026-10-26), and the morning round never fires on them, since they land after 05:30 or at weekends."""
    w0, w1 = window
    shown = [(i, e) for i, e in enumerate(cal.get("events") or []) if w0 <= e["date"] <= w1]
    if not shown:
        return {}, {}
    checked = datetime.combine(cal["checked"], time(0), TPE)
    out = {f"calendar.asia.{i}": SourceRef(f"calendar.asia.{i}", "other", e["url"], checked, f"亞洲事件行事曆：{e['label']}")
           for i, e in shown}
    done = [datetime.combine(e["date"], time.fromisoformat(e["time"]), TPE) <= now for _, e in shown]
    items = [f"{e['date']:%m/%d}（{WEEKDAYS[e['date'].weekday()]}）{e['time']} {e['label']}" + ("（已公布）" if d else "")
             for (_, e), d in zip(shown, done)]
    fact = Fact("evt.asia", tuple(out), f"亞洲事件（{w0:%m/%d}–{w1:%m/%d}，台灣時間；行事曆只有日期，數字不在資料包）："
                + "；".join(items), _values(released=sum(done), upcoming=len(done) - sum(done)), "asia_events")
    return {"evt.asia": fact}, out

def stock_fact(f: StockFeatures, info: StockInfo, src_keys: tuple[str, ...]) -> Fact:
    r = f.raw
    parts = [f"{f.code} {info.name}：前日收盤 {f.prev_close:g} 元" if f.prev_close else f"{f.code} {info.name}：收盤價缺值"]
    if f.ret5 is not None and f.ret20 is not None:
        parts.append(f"近 5 日 {f.ret5:+.1%}、近 20 日 {f.ret20:+.1%}")
    if r.get("yoy3m") is not None:
        acc = f"、加速度 {r['accel']:+.1%}" if r.get("accel") is not None else ""
        parts.append(f"近 3 月營收年增 {r['yoy3m']:+.1%}{acc}")
    else:
        parts.append("營收缺值")
    if r.get("flow_trust") is not None:
        parts.append(f"投信 10 日買超占 20 日均成交 {r['flow_trust']:+.1%}")
    values = _values(close=f.prev_close, ret5_pct=f.ret5 * 100 if f.ret5 is not None else None,
                     ret20_pct=f.ret20 * 100 if f.ret20 is not None else None,
                     rev_yoy3m_pct=r["yoy3m"] * 100 if r.get("yoy3m") is not None else None,
                     rev_accel_pp=r["accel"] * 100 if r.get("accel") is not None else None,
                     trust10_ratio=r.get("flow_trust"), foreign10_ratio=r.get("flow_foreign"),
                     adv20_100m=f.adv20 / 1e8 if f.adv20 else None)
    return Fact(f"stk.{f.code}", src_keys, "；".join(parts)[:500], values or {"close": 0.0})
