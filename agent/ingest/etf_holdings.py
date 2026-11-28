"""Active ETFs' largest holdings from MoneyDJ (vendor), for the Active Share check (design §5.4).

Each fund house publishes its full daily portfolio on its own site, in as many formats; MoneyDJ's 持股明細 page
carries the ten largest holdings of all 30 listed active ETFs in one format. The rows land in
inbox/active_etf_top15.csv, which stays the one file the Active Share check reads, so hand-filled rows still work.
"""
import csv
import re
from datetime import date, datetime, time
from pathlib import Path

from agent.ingest.http import http_get
from agent.ingest.snapshots import Snapshot, save_snapshot
from agent.timeutil import TPE, now_tpe

URL = "https://www.moneydj.com/ETF/X/Basic/Basic0007.xdjhtm?etfid={etf}.TW"
TW_ROW = re.compile(r"\((\d{4,6}[A-Z]?)\.TWO?\)\s+([\d.]+)")
ANY_ROW = re.compile(r"\([A-Za-z0-9.\-]+\.[A-Z]{2,3}\)\s+[\d.]+")
STOP_AFTER = 3                      # failures in a row: MoneyDJ is down, keep the file as it is


def parse_holdings(html: bytes) -> tuple[date, dict[str, float]] | None:
    """(data date, Taiwan holdings as weight ratios), or None when the page has no 持股明細 rows. A fund whose top
    ten are all foreign shares comes back with no Taiwan weights."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.decode("utf-8", "replace")))
    start = text.find("持股明細")
    if start < 0:
        return None
    end = text.find("googletag", start)
    seg = text[start:end if end > 0 else start + 4000]
    m = re.search(r"資料日期[：:]\s*(\d{4})/(\d{1,2})/(\d{1,2})", seg)
    if not m or not ANY_ROW.search(seg):
        return None
    return date(int(m[1]), int(m[2]), int(m[3])), {code: round(float(w) / 100, 6) for code, w in TW_ROW.findall(seg)}


def fetch_holdings(etf: str, store: Path) -> tuple[tuple[date, dict[str, float]] | None, Snapshot]:
    url = URL.format(etf=etf)
    body = http_get(url, relaxed_tls=True, tries=2, timeout=20, min_interval=1.0)
    parsed = parse_holdings(body)
    as_of = datetime.combine(parsed[0], time(18, 0), TPE) if parsed else now_tpe()
    return parsed, save_snapshot(store, f"vendor.moneydj_etf.{etf}", url, "vendor", as_of, body)


def _read(path: Path) -> dict[str, tuple[date, list[tuple[str, str]]]]:
    out: dict[str, tuple[date, list[tuple[str, str]]]] = {}
    if not path.exists():
        return out
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            as_of = (r.get("as_of") or "").strip()
            if not as_of:
                continue
            etf = r["etf"].strip()
            day, rows = out.setdefault(etf, (date.fromisoformat(as_of), []))
            ticker, weight = (r.get("ticker") or "").strip(), (r.get("weight") or "").strip()
            if ticker and weight:
                rows.append((ticker, weight))
    return out


def refresh_etf_csv(path: Path, etfs: list[str], store: Path, today: date) -> list[str]:
    """Bring the holdings file up to `today` (the latest trading day): a fund whose fetched list is newer replaces
    its rows; one that cannot be fetched keeps what the file has. Returns a note per fund left as it was."""
    rows = _read(path)
    notes: list[str] = []
    failed = 0
    for etf in etfs:
        if etf in rows and rows[etf][0] >= today:
            continue
        if failed >= STOP_AFTER:
            notes.append(f"MoneyDJ 連續 {STOP_AFTER} 檔抓不到，其餘沿用持股檔裡的資料")
            break
        try:
            parsed, _ = fetch_holdings(etf, store)
        except Exception as e:
            failed += 1
            notes.append(f"{etf}: MoneyDJ 持股抓不到（{type(e).__name__}）")
            continue
        failed = 0
        if parsed is None:
            notes.append(f"{etf}: MoneyDJ 頁面沒有持股明細")
        elif etf not in rows or parsed[0] > rows[etf][0]:
            day, weights = parsed
            rows[etf] = (day, [(c, f"{w:.6f}".rstrip("0").rstrip(".")) for c, w in
                               sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))])
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["etf", "as_of", "ticker", "weight"])
        for etf in sorted(set(etfs) | set(rows), key=lambda e: (etfs.index(e) if e in etfs else len(etfs), e)):
            if etf not in rows:
                w.writerows([[etf, "", "", ""]] * 15)          # still blank: room to fill by hand
                continue
            day, held = rows[etf]
            w.writerows([[etf, day.isoformat(), c, x] for c, x in held] or [[etf, day.isoformat(), "", ""]])
    return notes
