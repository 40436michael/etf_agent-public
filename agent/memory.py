"""The short memory that goes into the next packet (design §5.8): recent decisions, the LLM's contribution against
the program version (hypothetical NAVs), NAV against the index, program-only nights and recent gate errors.
Fixed ordering, no run times, at most `max_chars` characters (about 1k tokens)."""
from datetime import date

import pandas as pd

from agent.features.history import History

RECENT = 5


def _ok(journal: list[dict]) -> list[dict]:
    return sorted((r for r in journal if r.get("status") == "ok" and r.get("final_weights") is not None),
                  key=lambda r: (r["trade_date"], r.get("mode") != "prelim"))


def _ret(history: History, weights: dict[str, float], start: date, end: date) -> float:
    px = history.adj_close
    if start not in px.index or end not in px.index:
        return 0.0
    out = 0.0
    for c, w in weights.items():
        if c in px.columns and pd.notna(px.at[start, c]) and pd.notna(px.at[end, c]) and px.at[start, c]:
            out += w * (float(px.at[end, c]) / float(px.at[start, c]) - 1)
    return out


def contribution(journal: list[dict], history: History) -> dict[str, float]:
    """Cumulative hypothetical returns of the program version's and the final version's weights, held from each
    record's as-of close to the next record's."""
    recs = [r for r in _ok(journal) if r.get("baseline_weights") is not None]
    base = final = 1.0
    days = 0
    for r1, r2 in zip(recs, recs[1:]):
        a, b = date.fromisoformat(r1["asof"]), date.fromisoformat(r2["asof"])
        if b <= a:
            continue
        base *= 1 + _ret(history, r1["baseline_weights"], a, b)
        final *= 1 + _ret(history, r1["final_weights"], a, b)
        days += 1
    return {"baseline": base - 1, "final": final - 1, "days": days}


def memory_summary(journal: list[dict], history: History, panel: pd.DataFrame, max_chars: int = 1500) -> str:
    recs = [r for r in _ok(journal) if r.get("mode") == "prelim"]
    if not recs:
        return "記憶：還沒有過去的紀錄。"
    lines = []
    for r in recs[-RECENT:]:
        n = (r.get("llm") or {}).get("overrides")
        lines.append(f"- {r['trade_date'][5:]}：{r.get('regime_used')}、{r.get('version', 'program')}版"
                     f"{f'、override {n} 檔' if n else ''}、預估現金 {r.get('est_cash', 0):.1%}")
    c = contribution(journal, history)
    tail = [f"- LLM 貢獻（假想淨值，{c['days']} 段）：程式版 {c['baseline']:+.2%}、最終版 {c['final']:+.2%}"]
    first, last = recs[0], recs[-1]
    idx = panel["TAIEX"].dropna() if "TAIEX" in panel.columns else pd.Series(dtype=float)
    a, b = date.fromisoformat(first["asof"]), date.fromisoformat(last["asof"])
    if first.get("aum") and last.get("aum") and a in idx.index and b in idx.index and b > a:
        tail.append(f"- 資料包淨值 {last['aum'] / first['aum'] - 1:+.2%}，同期加權指數 {idx[b] / idx[a] - 1:+.2%}")
    tail.append(f"- 只交程式版的晚數：{sum(1 for r in recs if r.get('version') != 'llm')} / {len(recs)}")
    codes = sorted({code for r in recs[-RECENT:] for code in (r.get("llm") or {}).get("gate_codes") or []})
    tail.append(f"- 最近被閘門退回的原因：{'、'.join(codes) if codes else '無'}")
    while lines and len("\n".join(["記憶摘要："] + lines + tail)) > max_chars:
        lines.pop(0)
    return "\n".join(["記憶摘要："] + lines + tail)
