"""News headlines for holdings and shortlisted names (research item 4, 2026-10-27): one Google News search per stock,
the last three days, by name and code, so a name that is also a common word (統一, 創意) or part of another company's
name (深南電) finds the company; by name alone when no paper printed the code. Headlines are untrusted text, so only
the title, publisher and time are kept, made inert and cut short; the packet presents them as data, never as
instructions, and Claude has no tools to act on them."""
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

from agent.dplan.model import Fact
from agent.ingest.http import http_get
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE

URL = "https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
WINDOW = timedelta(days=3)
TITLE_MAX = 60
PER_STOCK = 2
STATEMENT_MAX = 200
TOTAL_MAX = 4000           # all news facts together: the packet stays within its budget (design §5.2)
GIVE_UP = 3                # the first three searches all failing means the source is down
# Headlines with these words go first, so a production halt is not crowded out by newer price chatter.
RISK_WORDS = ("下修", "調降", "虧損", "衰退", "減產", "停工", "停產", "火災", "爆炸", "訴訟", "侵權", "罰", "裁員", "違約",
              "跳票", "掏空", "調查", "搜索", "起訴", "延後", "取消", "砍單", "流失", "制裁", "禁令", "管制", "召回",
              "跌停", "重挫", "暴跌", "降評", "警示", "處置", "澄清", "利空")
# Forum posts and quote pages: not news, and their alarmed titles would take the risk-word places.
NOT_NEWS = ("股市爆料同學會", "個股概覽", "討論牆")


@dataclass(frozen=True)
class Headline:
    code: str
    title: str
    publisher: str
    published: datetime


def clean(text: str, limit: int = TITLE_MAX) -> str:
    """Untrusted text made inert: entities decoded, links, markup and control characters removed, cut to `limit`."""
    t = html.unescape(text)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"[\x00-\x1f\x7f`<>{}\[\]\\|#*_~$]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limit else t[:limit - 1] + "…"


def base_name(name: str) -> str:
    """The name headlines use: 世芯-KY → 世芯."""
    return re.sub(r"[-－]?KY$|\*$", "", name).strip()


def parse_rss(body: bytes, code: str, names: tuple[str, ...], exclude: tuple[str, ...], now: datetime) -> list[Headline]:
    """Items, in feed order, published in the last three days whose title names the stock; a longer stock name that
    contains it (南亞科 for 南亞) does not count."""
    out = []
    for item in ET.fromstring(body).iter("item"):
        src = item.find("source")
        publisher = (src.text or "").strip() if src is not None else ""
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(TPE)
        except (TypeError, ValueError):
            continue
        if not now - WINDOW <= published <= now + timedelta(hours=1):
            continue
        title = (item.findtext("title") or "").strip()
        if publisher and title.endswith(f" - {publisher}"):           # Google appends the publisher to the title
            title = title[:-len(publisher) - 3]
        if any(w in title for w in NOT_NEWS):
            continue
        probe = title
        for longer in exclude:
            probe = probe.replace(longer, "")
        if any(n in probe for n in names):
            out.append(Headline(code, clean(title), clean(publisher, 20) or "未具名媒體", published))
    return out


def pick(heads: list[Headline], n: int = PER_STOCK) -> list[Headline]:
    """Headlines with risk words first, then the newest; one per title."""
    out, seen = [], set()
    for h in sorted(heads, key=lambda h: (not any(w in h.title for w in RISK_WORDS), -h.published.timestamp())):
        if h.title not in seen:
            seen.add(h.title)
            out.append(h)
    return out[:n]


def _search(q: str, code: str, names: tuple[str, ...], exclude: tuple[str, ...], now: datetime,
            interval: float) -> tuple[str, bytes, list[Headline]]:
    url = URL.format(q=urllib.parse.quote(q))
    body = http_get(url, min_interval=interval, tries=2, timeout=20)
    return url, body, parse_rss(body, code, names, exclude, now)


def fetch_news(stocks: dict[str, str], store: Path, now: datetime, all_names: list[str],
               interval: float = 1.0) -> tuple[dict[str, list[Headline]], list[Snapshot]]:
    """`stocks`: code → name. A stock whose query fails is left out of the result, so the caller can count them;
    when every query fails, the source is down and the caller's note says so."""
    out, snaps, failed = {}, [], 0
    for code, name in sorted(stocks.items()):
        base = base_name(name)
        names = (base, name)
        longer = tuple(n for n in all_names if base in n and n not in names)
        try:
            url, body, heads = _search(f"{base} {code} when:3d", code, names, longer, now, interval)
        except Exception:                   # one stock's query failing must not lose the others
            failed += 1
            if not out and failed >= GIVE_UP:
                break                       # the source is down: do not hold the run up stock by stock
            continue
        if not heads:
            try:
                url, body, heads = _search(f"{base} when:3d", code, names, longer, now, interval)
            except Exception:               # the empty answer by name and code stands
                pass
        snaps.append(save_snapshot(store, f"news.google.{code}", url, "media", now, body))
        out[code] = heads
    if stocks and not out:
        raise RuntimeError(f"none of the {len(stocks)} news searches answered")
    return out, snaps


# Themes no single stock's search finds (11/12: the NYT story on NVIDIA's CEO took the AI group down 4%, and no
# holding's headline named it): key → (label, query, words a title must contain).
THEMES = {"nvidia": ("輝達相關", "輝達 OR 黃仁勳 OR NVIDIA when:1d", ("輝達", "黃仁勳", "NVIDIA", "Nvidia", "NVDA")),
          "us_tech": ("美股科技", "美股 OR 費半 OR 那斯達克 when:1d", ("美股", "費半", "那斯達克", "科技股"))}
THEME_HOURS = 12
PER_THEME = 3


def parse_theme_rss(body: bytes, key: str, words: tuple[str, ...], now: datetime, hours: int = THEME_HOURS
                    ) -> list[Headline]:
    """Items of the last `hours` whose title has one of the theme's words."""
    return [h for h in parse_rss(body, f"theme.{key}", words, (), now) if h.published >= now - timedelta(hours=hours)]


def fetch_theme_news(store: Path, now: datetime, hours: int = THEME_HOURS,
                     interval: float = 1.0) -> tuple[dict[str, list[Headline]], list[Snapshot]]:
    """One Google News search per theme; a theme whose search fails is left out."""
    out, snaps = {}, []
    for key, (_, q, words) in THEMES.items():
        url = URL.format(q=urllib.parse.quote(q))
        try:
            body = http_get(url, min_interval=interval, tries=2, timeout=20)
        except Exception:
            continue
        snaps.append(save_snapshot(store, f"news.google.theme.{key}", url, "media", now, body))
        out[key] = parse_theme_rss(body, key, words, now, hours)
    return out, snaps


def theme_facts(heads: dict[str, list[Headline]], hours: int = THEME_HOURS) -> dict[str, Fact]:
    """`news.theme.<key>`: up to three headlines with publisher and time, risk words first."""
    out = {}
    for key, hs in heads.items():
        picked = pick(hs, PER_THEME)
        while picked:
            items = "；".join(f"「{h.title}」（{h.publisher} {h.published:%m/%d %H:%M}）" for h in picked)
            statement = f"{THEMES[key][0]}（近 {hours} 小時）新聞標題：{items}"
            if len(statement) <= STATEMENT_MAX:
                break
            picked = picked[:-1]
        if picked:
            out[f"news.theme.{key}"] = Fact(f"news.theme.{key}", (f"news.google.theme.{key}",), statement,
                                            {"headlines": float(len(picked))}, "news")
    return out


def news_facts(heads: dict[str, list[Headline]], names: dict[str, str], held: set[str],
               max_total: int = TOTAL_MAX) -> dict[str, Fact]:
    """`news.<code>`: up to two headlines with publisher and time; holdings first, then the shortlist, until the
    facts together reach `max_total` characters."""
    out, total = {}, 0
    for code in sorted(heads, key=lambda c: (c not in held, c)):
        picked = pick(heads[code])
        while picked:
            items = "；".join(f"「{h.title}」（{h.publisher} {h.published:%m/%d %H:%M}）" for h in picked)
            statement = f"{code} {names[code]} " if code in names else f"{code} "
            statement += f"近 3 日新聞標題：{items}"
            if len(statement) <= STATEMENT_MAX:
                break
            picked = picked[:-1]
        if not picked or total + len(statement) > max_total:
            continue
        total += len(statement)
        out[f"news.{code}"] = Fact(f"news.{code}", (f"news.google.{code}",), statement,
                                   {"headlines": float(len(picked))}, "news")
    return out
