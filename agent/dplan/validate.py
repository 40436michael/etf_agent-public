"""D-Plan checks: the v4.3 schema plus the writing guide's eight pre-submission self-checks (C1–C8)."""
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

from agent.config import REPO_ROOT
from agent.ingest.datapack import DataPack
from agent.risk.simulate import Order, official_target_shares, simulate
from agent.universe import StockInfo

SCHEMA_PATH = REPO_ROOT / "schemas" / "D-Plan.schema_v4.3.json"
LAYERS = (("sources", "source_id", "S"), ("observations", "obs_id", "O"),
          ("inferences", "inf_id", "I"), ("decisions", "decision_id", "D"))
SELLS = ("TRIM", "SELL_ALL")


@dataclass(frozen=True)
class Issue:
    code: str
    message: str


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def check_schema(doc: dict) -> list[Issue]:
    return [Issue("SCHEMA", f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}")
            for e in sorted(_validator().iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))]


def check_reference_chain(doc: dict) -> list[Issue]:
    """C1: every reference resolves, and ids run 1, 2, 3… without padding, gaps or repeats."""
    issues = []
    ids = {}
    for layer, key, prefix in LAYERS:
        got = [x.get(key, "") for x in doc.get(layer, [])]
        ids[prefix] = set(got)
        if got != [f"{prefix}{i}" for i in range(1, len(got) + 1)]:
            issues.append(Issue("ID_FORMAT", f"{layer} ids must be {prefix}1..{prefix}{len(got)} in order: {got}"))

    def need(refs, prefix, where):
        for r in refs:
            if r not in ids[prefix]:
                issues.append(Issue("REF_MISSING", f"{where} cites {r}, which does not exist"))

    for o in doc.get("observations", []):
        need(o.get("source_ref", []), "S", o.get("obs_id"))
    need(doc.get("market_view", {}).get("basis_refs", []), "O", "market_view")
    for i in doc.get("inferences", []):
        need(i.get("premise_refs", []), "O", i.get("inf_id"))
    for d in doc.get("decisions", []):
        need(d.get("inference_refs", []), "I", d.get("decision_id"))
        need(d.get("funding_for", []), "D", d.get("decision_id"))
    for n in doc.get("no_trade_decisions", []):
        need(n.get("reason_refs", []), "I", f"no_trade {n.get('ticker')}")
    for o in doc.get("orders", []):
        need([o.get("decision_ref")], "D", f"order {o.get('ticker')}")
    return issues


def _doc_orders(doc: dict) -> list[Order]:
    return [Order(o["ticker"], o["side"], o["shares"]) for o in doc.get("orders", [])]


def check_orders(doc: dict, nav_tradable: float, prev_close: dict[str, float],
                 current_shares: dict[str, int]) -> list[Issue]:
    """C2: orders equal the official derivation from each decision's target_weight."""
    issues = []
    by_ref = {}
    for o in doc.get("orders", []):
        by_ref.setdefault(o["decision_ref"], []).append(o)
    for d in doc.get("decisions", []):
        t = d["ticker"]
        if t not in prev_close:
            issues.append(Issue("ORDER_MISMATCH", f"{d['decision_id']} {t}: no previous close to derive from"))
            continue
        target = official_target_shares(d["target_weight"], nav_tradable, prev_close[t])
        diff = target - current_shares.get(t, 0)
        expect = [] if diff == 0 else [(t, "BUY" if diff > 0 else "SELL", abs(diff))]
        got = [(o["ticker"], o["side"], o["shares"]) for o in by_ref.get(d["decision_id"], [])]
        if got != expect:
            issues.append(Issue("ORDER_MISMATCH", f"{d['decision_id']} {t}: derived {expect}, document has {got}"))
    known = {d["decision_id"] for d in doc.get("decisions", [])}
    for ref in by_ref:
        if ref not in known:
            issues.append(Issue("ORDER_MISMATCH", f"orders cite unknown decision {ref}"))
    return issues


def check_posture_direction(doc: dict, nav_tradable: float, prev_close: dict[str, float],
                            current_shares: dict[str, int], tolerance: float = 0.02) -> list[Issue]:
    """C3 (direction): increase → net buy; reduce → net sell; hold → |net| ≤ tolerance × NAV."""
    net = sum((1 if o.side == "BUY" else -1) * o.shares * prev_close[o.ticker] for o in _doc_orders(doc))
    intent = doc["market_view"]["posture"]["net_exposure_intent"]
    ok = {"increase": net > 0, "reduce": net < 0, "hold": abs(net) <= tolerance * nav_tradable}[intent]
    return [] if ok else [Issue("POSTURE_DIRECTION", f"intent {intent} but net flow is {net:,.0f}")]


def _prices(dp: DataPack, prev_close: dict[str, float]) -> dict[str, float]:
    return {c: 0.0 for c in dp.tradable_shares} | dp.prices_from_pack | prev_close


def _sim(doc: dict, dp: DataPack, prev_close: dict[str, float], rules: dict, orders: list[Order] | None = None):
    return simulate(dp.account.cash, dp.tradable_shares, _prices(dp, prev_close),
                    _doc_orders(doc) if orders is None else orders, rules["fee_rate"], rules["sell_tax_rate"])


def check_cash_range(doc: dict, dp: DataPack, prev_close: dict[str, float], rules: dict) -> list[Issue]:
    """C3 (cash): the estimated post-trade cash ratio sits inside the declared range."""
    lo, hi = doc["market_view"]["posture"]["target_cash_pct_range"]
    est = _sim(doc, dp, prev_close, rules).cash_ratio_after
    return [] if lo <= est <= hi else [Issue("CASH_RANGE", f"estimated cash {est:.4f} outside [{lo}, {hi}]")]


def check_post_trade(doc: dict, dp: DataPack, prev_close: dict[str, float], rules: dict) -> list[Issue]:
    """C4: 20–30 holdings, no bought name over its cap, cash between 0 and 25%. The cap binds what the day buys (the
    rule voids the whole day's trades); a holding over it from price moves alone is only noted, with five trading days
    to trim, and one halted today cannot be trimmed at all."""
    orders = _doc_orders(doc)
    bought = {o.ticker for o in orders if o.side == "BUY"}
    sim = _sim(doc, dp, prev_close, rules, orders)
    issues = []
    lo, hi = rules["holdings"]["min"], rules["holdings"]["max"]
    if not lo <= sim.holdings_count_after <= hi:
        issues.append(Issue("HOLDINGS_COUNT", f"{sim.holdings_count_after} holdings after trading, need {lo}–{hi}"))
    caps = rules["weight_cap"]
    for t, w in sorted(sim.weights_after.items()):
        cap = caps.get(t, caps["default"])
        if w > cap and t in bought:
            issues.append(Issue("WEIGHT_CAP", f"{t} weight {w:.4f} > {cap}"))
    c = sim.cash_ratio_after
    if c < rules["cash_ratio"]["min"] or c > rules["cash_ratio"]["max"]:
        issues.append(Issue("CASH_BOUNDS", f"cash ratio {c:.4f} outside 0–{rules['cash_ratio']['max']}"))
    return issues


def check_theme_share(doc: dict, dp: DataPack, prev_close: dict[str, float], universe: dict[str, StockInfo],
                      min_ai_share: float, rules: dict) -> list[Issue]:
    """C5: the AI theme keeps at least the regime's minimum share of NAV; a regular day that already starts
    below it must not lower it further (the gate's rule for our own buffers)."""
    def share(orders=None) -> float:
        sim = _sim(doc, dp, prev_close, rules, orders)
        return sum(w for t, w in sim.weights_after.items() if t in universe and universe[t].is_ai)

    after = share()
    if after >= min_ai_share:
        return []
    start = share([])
    if not dp.is_day1 and start < min_ai_share and after >= start - 1e-6:
        return []
    return [Issue("THEME_SHARE", f"AI share {after:.4f} < {min_ai_share}")]


def check_funding(doc: dict, dp: DataPack, prev_close: dict[str, float], rules: dict) -> list[Issue]:
    """C6: funding sells point at same-day BUY/ADD decisions, and the cash gap really exists."""
    issues = []
    decisions = {d["decision_id"]: d for d in doc.get("decisions", [])}
    marked = [d for d in decisions.values() if d.get("funding_for")]
    for d in marked:
        if d["action"] not in SELLS:
            issues.append(Issue("FUNDING_TARGET", f"{d['decision_id']} is {d['action']}, only sells can fund"))
        for ref in d["funding_for"]:
            if decisions.get(ref, {}).get("action") not in ("BUY", "ADD"):
                issues.append(Issue("FUNDING_TARGET", f"{d['decision_id']} funds {ref}, which is not a BUY/ADD"))
    if marked:
        refs = {d["decision_id"] for d in marked}
        rest = [Order(o["ticker"], o["side"], o["shares"]) for o in doc["orders"] if o["decision_ref"] not in refs]
        lo = doc["market_view"]["posture"]["target_cash_pct_range"][0]
        without = _sim(doc, dp, prev_close, rules, rest).cash_ratio_after
        if without >= lo:
            issues.append(Issue("FUNDING_NO_GAP", f"without the funding sells cash is {without:.4f} ≥ {lo}"))
    return issues


def check_coverage(doc: dict, dp: DataPack) -> list[Issue]:
    """C7: every row of yesterday's holdings appears exactly once in decisions or no_trade_decisions."""
    seen: dict[str, int] = {}
    for x in doc.get("decisions", []) + doc.get("no_trade_decisions", []):
        seen[x["ticker"]] = seen.get(x["ticker"], 0) + 1
    issues = [Issue("COVERAGE_DUPLICATE", f"{t} appears {n} times") for t, n in sorted(seen.items()) if n > 1]
    issues += [Issue("COVERAGE_MISSING", f"holding {h.code} has no decision")
               for h in dp.holdings or () if h.code not in seen]
    return issues


def check_filename(path: Path, doc: dict) -> list[Issue]:
    """C8: D-Plan_<team_id>_<trade_date>.json, matching the JSON content."""
    expect = f"D-Plan_{doc['team_id']}_{doc['trade_date']}.json"
    name = Path(path).name
    if name != expect or not re.fullmatch(r"[A-Za-z0-9_-]+\.json", name):
        return [Issue("FILENAME", f"file is {name}, expected {expect}")]
    return []


def self_check(doc: dict, dp: DataPack, prev_close: dict[str, float], universe: dict[str, StockInfo],
               rules: dict, min_ai_share: float, path: Path | None = None) -> list[Issue]:
    nav = dp.account.nav_tradable
    px = _prices(dp, prev_close)
    issues = check_schema(doc) + check_reference_chain(doc)
    issues += check_orders(doc, nav, px, dp.tradable_shares)
    issues += check_posture_direction(doc, nav, px, dp.tradable_shares, rules["posture_hold_tolerance"])
    issues += check_cash_range(doc, dp, prev_close, rules)
    issues += check_post_trade(doc, dp, prev_close, rules)
    issues += check_theme_share(doc, dp, prev_close, universe, min_ai_share, rules)
    issues += check_funding(doc, dp, prev_close, rules)
    issues += check_coverage(doc, dp)
    if path is not None:
        issues += check_filename(path, doc)
    return issues
