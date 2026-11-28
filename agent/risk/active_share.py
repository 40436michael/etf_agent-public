"""Active Share against each listed active ETF (競賽重點整理 §12.3; design §5.4 buffer).

AS = ½ × Σ|w − v| over the union of both top-15 lists, missing weights count as 0, and our weights are
fractions of total NAV (not renormalised). Our buffer: AS ≥ 25% and at least 5 of our top 15 outside
that ETF's top 15.
"""
import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TSMC = "2330"
TOLERANCE = 1e-9


@dataclass(frozen=True)
class EtfTop:
    etf: str
    as_of: date
    weights: dict[str, float]


def our_top15(weights_nav: dict[str, float], n: int = 15) -> dict[str, float]:
    ranked = sorted(((c, w) for c, w in weights_nav.items() if w > 0), key=lambda x: (-x[1], x[0]))
    return dict(ranked[:n])


def active_share(ours: dict[str, float], etf: dict[str, float]) -> float:
    return 0.5 * sum(abs(ours.get(c, 0.0) - etf.get(c, 0.0)) for c in set(ours) | set(etf))


def check_active_share(weights_nav: dict[str, float], etfs: list[EtfTop], min_as: float,
                       min_diff: int) -> list[tuple[str, float, int]]:
    top = our_top15(weights_nav)
    failing = []
    for e in etfs:
        a = active_share(top, e.weights)
        diff = sum(1 for c in top if c not in e.weights)
        if a < min_as - TOLERANCE or diff < min_diff:
            failing.append((e.etf, a, diff))
    return sorted(failing, key=lambda f: f[1])


def load_etf_tops(path: Path, today: date, etf_codes: list[str], max_age_days: int,
                  trading_days: list[date] | None = None) -> tuple[list[EtfTop], list[str]]:
    """CSV columns etf,as_of,ticker,weight (weight as a ratio). A row with only as_of means the fund holds no Taiwan
    shares among its largest holdings. Notes list missing or stale ETFs; with `trading_days` the age counts trading
    days, so a typhoon closure or a holiday does not age a list that nobody could have updated."""
    rows: dict[str, dict] = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if not (r.get("as_of") or "").strip():
                continue
            e = rows.setdefault(r["etf"].strip(), {"as_of": date.fromisoformat(r["as_of"].strip()), "weights": {}})
            if (r.get("ticker") or "").strip() and (r.get("weight") or "").strip():
                e["weights"][r["ticker"].strip()] = float(r["weight"])
    tops = [EtfTop(etf, v["as_of"], v["weights"]) for etf, v in rows.items()]
    notes = []
    for code in etf_codes:
        if code not in rows:
            notes.append(f"{code}: 沒有前 15 大持股資料")
        elif _age(rows[code]["as_of"], today, trading_days) > max_age_days:
            notes.append(f"{code}: 持股日期 {rows[code]['as_of']} 已過期")
    return tops, notes


def _age(as_of: date, today: date, trading_days: list[date] | None) -> int:
    if trading_days is None:
        return (today - as_of).days
    return sum(1 for d in trading_days if as_of < d <= today)


def fix_active_share(weights_nav: dict[str, float], ranked_candidates: list[str], etfs: list[EtfTop],
                     cfg: dict) -> tuple[dict[str, float], list[str]]:
    """Swap the lowest-ranked overlapping holding (never TSMC) for the next candidate outside every ETF's
    top 15, keeping its weight, until every ETF passes. If that cannot be done the weights come back as far as
    they got, with a note; the gate decides (raising here would stop the whole run, and a missed day is a strike)."""
    w = dict(weights_nav)
    rank = {c: i for i, c in enumerate(ranked_candidates)}
    in_any_etf = set().union(*(e.weights for e in etfs)) if etfs else set()
    notes = []
    for _ in range(cfg["max_swaps"]):
        failing = check_active_share(w, etfs, cfg["min"], cfg["min_diff_names"])
        if not failing:
            return w, notes
        etf = next(e for e in etfs if e.etf == failing[0][0])
        overlap = [c for c in our_top15(w) if c in etf.weights and c != TSMC]
        if not overlap:
            break
        out = max(overlap, key=lambda c: (rank.get(c, len(rank)), c))
        new = next((c for c in ranked_candidates if c not in w and c not in in_any_etf), None)
        if new is None:
            break
        w[new] = w.pop(out)
        notes.append(f"Active Share {etf.etf} {failing[0][1]:.1%}: {out} → {new}")
    failing = check_active_share(w, etfs, cfg["min"], cfg["min_diff_names"])
    if failing:
        notes.append(f"Active Share still short after {len(notes)} swaps: "
                     + ", ".join(f"{e} {a:.1%}/{d} names" for e, a, d in failing))
    return w, notes
