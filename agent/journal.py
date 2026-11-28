"""memory/journal.jsonl: one record per run; the next run reads its regime state, holding dates and NAV."""
import json
from datetime import date
from pathlib import Path


def append_journal(memory_dir: Path, record: dict) -> None:
    Path(memory_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(memory_dir) / "journal.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def load_journal(memory_dir: Path) -> list[dict]:
    p = Path(memory_dir) / "journal.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def regime_state(records: list[dict]) -> tuple[str | None, int | None, int | None]:
    """(previous regime, trading days since it changed, direction of that change) from the version that stood on
    each trade date: the day's last successful record, so a morning version that changed the regime counts."""
    order = {"risk_off": 0, "neutral": 1, "risk_on": 2}
    stood = {str(r.get("trade_date")): r["regime_used"] for r in records
             if r.get("status") == "ok" and r.get("mode") in ("prelim", "final") and r.get("regime_used")}
    used = [stood[d] for d in sorted(stood)]
    if not used:
        return None, None, None
    prev, days = used[-1], 0
    for r in reversed(used):
        if r != prev:
            return prev, days, 1 if order[prev] > order[r] else -1
        days += 1
    return prev, days, None


def holding_days(records: list[dict], held: set[str], trade_date: date, trading_days: list) -> dict[str, int]:
    """Trading days each held stock has been owned, from the `holdings_since` of the last successful run."""
    since = next((r.get("holdings_since", {}) for r in reversed(records) if r.get("status") == "ok"), {})
    days = sorted(date.fromisoformat(str(d)) for d in trading_days)
    out = {}
    for c in held:
        start = since.get(c)
        out[c] = sum(1 for d in days if date.fromisoformat(start) <= d < trade_date) if start else 10 ** 6
    return out


def drawdown(records: list[dict], aum_now: float) -> float:
    peak = max([r["aum"] for r in records if r.get("aum")] + [aum_now])
    return 1 - aum_now / peak if peak else 0.0
