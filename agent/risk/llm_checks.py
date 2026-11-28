"""Gate checks that exist only for the LLM version (design §5.4, §6.7): the tilt budget, holding-flag answers,
the target cash, how far mechanical fixes moved the book, and numbers in Claude's text (a warning only, §5.4 P1)."""
import re
from dataclasses import dataclass

from agent.dplan.merge import MergeResult
from agent.dplan.model import Fact
from agent.features.shortlist import HoldingFlag
from agent.llm.decision import Decision
from agent.risk.gate import GateError

TOL = 1e-6
NUMBER = re.compile(r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|億|張|元|倍)")


@dataclass(frozen=True)
class TiltBudget:
    budget: float
    per_name: float
    tsmc_per_name: float
    max_new: int
    max_drop: int


def budget_for(strategy: dict, key: str, is_day1: bool, confidence: str) -> TiltBudget:
    tb = strategy["tilt_budget"]
    b = tb[key]
    budget = b["budget"] * (tb["low_confidence_mult"] if confidence == "low" else 1.0)
    max_new = b["max_new_day1"] if is_day1 and "max_new_day1" in b else b["max_new"]
    return TiltBudget(budget, b["per_name"], b.get("tsmc_per_name", b["per_name"]), max_new, b["max_drop"])


def check_tilt(anchor: dict[str, float], intended: dict[str, float], b: TiltBudget, shortlist: set[str],
               tsmc: str) -> list[GateError]:
    """`intended` is the anchor with Claude's overrides applied (before the target-cash scaling)."""
    errs = []
    names = sorted(set(anchor) | set(intended))
    dev = {c: intended.get(c, 0.0) - anchor.get(c, 0.0) for c in names}
    total = sum(abs(d) for d in dev.values())
    if total > b.budget + TOL:
        errs.append(GateError("E_TILT", "tilt/total", round(total, 4), f"≤ {b.budget:.0%}", "縮小偏離的幅度或檔數"))
    for c, d in dev.items():
        cap = b.tsmc_per_name if c == tsmc else b.per_name
        if abs(d) > cap + TOL:
            errs.append(GateError("E_TILT", f"tilt/{c}", round(d, 4), f"單檔 ≤ {cap:.0%}", f"把 {c} 的偏離縮到 {cap:.0%} 以內"))
    new = [c for c in names if intended.get(c, 0.0) > TOL and anchor.get(c, 0.0) <= TOL]
    for c in new:
        if c not in shortlist:
            errs.append(GateError("E_TILT", f"tilt/{c}", c, "短名單裡的股票", f"{c} 不在短名單，改從第 6 段挑"))
    if len(new) > b.max_new:
        errs.append(GateError("E_TILT", "tilt/new", len(new), f"新增 ≤ {b.max_new} 檔", "減少新增的股票"))
    dropped = [c for c in names if anchor.get(c, 0.0) > TOL and intended.get(c, 0.0) <= TOL]
    if len(dropped) > b.max_drop:
        errs.append(GateError("E_TILT", "tilt/drop", len(dropped), f"剔除 ≤ {b.max_drop} 檔", "減少出清的股票"))
    return errs


def check_flags(flags: list[HoldingFlag], d: Decision, moved: dict[str, float] | None = None) -> list[GateError]:
    """`moved`: holdings whose final shares differ from today's (compliance trades aside) → today's weight."""
    answered = {f.ticker: f.response for f in d.flag_responses}
    overridden = {o.ticker for o in d.overrides}
    errs = []
    for t in sorted({f.ticker for f in flags}):
        kinds = "、".join(f.kind for f in flags if f.ticker == t)
        if t not in answered:
            errs.append(GateError("E_FLAG_UNANSWERED", f"flags/{t}", kinds, "每個旗標都要回應", f"回應 {t} 的旗標"))
        elif answered[t] == "override" and t not in overridden:
            errs.append(GateError("E_FLAG_UNANSWERED", f"flags/{t}", "override", "overrides 裡要有這檔",
                                  f"在 overrides 列出 {t}，或改回應 follow_baseline／keep"))
        elif answered[t] == "keep" and t in (moved or {}):
            errs.append(GateError("E_FLAG_KEEP", f"flags/{t}", "keep", "keep 的股票股數不變",
                                  f"{t} 的股數會變：要維持，在 overrides 把 {t} 設成現有權重 {moved[t]:.2%}；"
                                  "或改回應 follow_baseline"))
    return errs


def check_cash_target(d: Decision, regime_cash: tuple[float, float]) -> list[GateError]:
    lo, hi = regime_cash
    if lo - TOL <= d.target_cash <= hi + TOL:
        return []
    return [GateError("E_CASH_BAND", "market_view/target_cash_bp", round(d.target_cash, 4), f"{lo:.2%}–{hi:.2%}",
                      "目標現金放在所選盤勢的範圍內")]


def check_mechanical(m: MergeResult, limit: float = 0.05) -> list[GateError]:
    if m.mechanical_l1 <= limit + TOL:
        return []
    return [GateError("E_MECHANICAL", "merge", round(m.mechanical_l1, 4), f"機械修正 ≤ {limit:.0%} NAV",
                      "調整超出上限或換手額度，改成可執行的權重：" + "；".join(m.fixes[:3]))]


def _numbers(text: str) -> list[float]:
    return [abs(float(n.replace(",", ""))) for n, _ in NUMBER.findall(text)]


def number_warnings(texts: list[tuple[str, tuple[str, ...]]], facts: dict[str, Fact],
                    rule_numbers: set[float]) -> list[str]:
    """Numbers with a unit (%、億、張、元、倍) in Claude's text that the cited facts do not contain."""
    out = []
    for text, keys in texts:
        cited = [facts[k] for k in keys if k in facts]
        known = [abs(float(x.replace(",", ""))) for f in cited for x in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", f.statement)]
        known += [abs(v) * m for f in cited for v in f.values.values() for m in (1, 100)]
        for x in _numbers(text):
            tol = max(0.051, 0.005 * x)
            if any(abs(x - r) <= tol for r in rule_numbers) or any(abs(x - k) <= tol for k in known):
                continue
            out.append(f"數字 {x:g} 不在引用的事實 {list(keys)} 裡：{text[:60]}")
    return out
