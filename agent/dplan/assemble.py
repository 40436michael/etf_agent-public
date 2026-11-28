"""Build a D-Plan v4.3 document from target share counts, facts and inferences (design §5.5)."""
import json
import math
import re
from datetime import datetime
from pathlib import Path

from agent.dplan.model import PlanInputs, PlanTooLarge
from agent.ingest.datapack import require_settled
from agent.risk.simulate import Order, lot_midpoint_weight, official_target_shares, simulate
from agent.timeutil import iso

ACTION_ORDER = {"SELL_ALL": 0, "TRIM": 1, "ADD": 2, "BUY": 3}
FACT_KEY = re.compile(r"\s*(?<![A-Za-z0-9_.])((?:stk|mkt|evt)\.[A-Za-z0-9_]+|acct)(?![A-Za-z0-9_])\s*")


def readable_text(text: str | None, fact_ids: dict[str, str]) -> str | None:
    """Our fact keys never reach the D-Plan's prose: a cited one becomes its observation id, any other is dropped."""
    def sub(m: re.Match) -> str:
        lead, trail = m.group(0)[:m.start(1) - m.start(0)], m.group(0)[m.end(1) - m.start(0):]
        return lead + fact_ids[m.group(1)] + trail if m.group(1) in fact_ids else ""
    return FACT_KEY.sub(sub, text) if text else text


def _action(current: int, target: int) -> str:
    if target > current:
        return "BUY" if current == 0 else "ADD"
    return "SELL_ALL" if target == 0 else "TRIM"


def _cash_band(est: float, halfwidth: float, cash_max: float) -> list[float]:
    lo = max(0.0, math.floor((est - halfwidth) * 1e4) / 1e4)
    hi = min(cash_max, math.ceil((est + halfwidth) * 1e4) / 1e4)
    return [lo, hi]


def build_dplan(inp: PlanInputs, rules: dict) -> dict:
    dp = inp.dp
    require_settled(dp)
    nav = dp.account.nav_tradable
    lot = rules["lot_size"]
    fee, tax = rules["fee_rate"], rules["sell_tax_rate"]
    caps = rules["schema_caps"]
    current = dp.tradable_shares
    pack_price = {h.code: h.close_price for h in dp.holdings}

    held = [h.code for h in dp.holdings]
    for code in held:
        if code not in inp.plans:
            raise ValueError(f"coverage: {code}")

    # Prices for NAV: the platform counts a holding without a close as 0.
    px = {c: 0.0 for c in current} | {c: p for c, p in pack_price.items() if p is not None} | inp.prev_close

    decisions, no_trade = [], []
    for code in sorted(inp.plans):
        plan = inp.plans[code]
        cur, tgt = current.get(code, 0), plan.target_shares
        if tgt % lot or tgt < 0:
            raise ValueError(f"{code}: target {tgt} is not a whole number of lots")
        if tgt != cur and (inp.prev_close.get(code) is None or (code in pack_price and pack_price[code] is None)):
            raise ValueError(f"{code}: no previous close, so it must be held unchanged")
        if tgt == cur:
            if code in held:
                no_trade.append(plan)
            continue
        price = inp.prev_close[code]
        tw = round(lot_midpoint_weight(tgt // lot, price, nav, lot), 8)
        if official_target_shares(tw, nav, price, lot) != tgt:
            raise AssertionError(f"{code}: official formula does not land on {tgt} shares")
        decisions.append({"plan": plan, "action": _action(cur, tgt), "tw": tw, "price": price,
                          "cur": cur, "tgt": tgt})
    decisions.sort(key=lambda d: (ACTION_ORDER[d["action"]], d["plan"].ticker))
    for i, d in enumerate(decisions, 1):
        d["id"] = f"D{i}"
        d["order"] = Order(d["plan"].ticker, "BUY" if d["tgt"] > d["cur"] else "SELL", abs(d["tgt"] - d["cur"]))

    orders = [d["order"] for d in decisions]
    sim = simulate(dp.account.cash, current, px, orders, fee, tax)
    tol = rules["posture_hold_tolerance"]
    intent = "increase" if sim.net_buy_ratio > tol else "reduce" if sim.net_buy_ratio < -tol else "hold"
    band = _cash_band(sim.cash_ratio_after, inp.cash_band_halfwidth, rules["cash_ratio"]["max"])

    buys = sorted((d for d in decisions if d["order"].side == "BUY"),
                  key=lambda d: (-d["order"].shares * d["price"], d["id"]))
    for d in decisions:
        if d["order"].side != "SELL" or not buys:
            continue
        rest = [o for o in orders if o is not d["order"]]
        if simulate(dp.account.cash, current, px, rest, fee, tax).cash_ratio_after < band[0]:
            d["funding_for"] = [b["id"] for b in buys[:caps["funding_for"]]]

    # Renumber: inferences by first citation, facts by market view then inferences, sources by facts.
    inf_ids: dict[str, str] = {}
    for plan in [d["plan"] for d in decisions] + no_trade:
        for k in plan.inference_keys:
            inf_ids.setdefault(k, f"I{len(inf_ids) + 1}")
    fact_ids: dict[str, str] = {}
    for k in list(inp.market_view.fact_keys) + [f for i in inf_ids for f in inp.inferences[i].fact_keys]:
        fact_ids.setdefault(k, f"O{len(fact_ids) + 1}")
    src_ids: dict[str, str] = {}
    for f in fact_ids:
        for s in inp.facts[f].source_keys:
            src_ids.setdefault(s, f"S{len(src_ids) + 1}")

    counts = {"sources": len(src_ids), "observations": len(fact_ids), "inferences": len(inf_ids),
              "decisions": len(decisions), "no_trade_decisions": len(no_trade), "orders": len(orders),
              "basis_refs": len(inp.market_view.fact_keys)}
    for name, n in counts.items():
        if n > caps[name]:
            raise PlanTooLarge(f"{name}: {n} > {caps[name]}")
    for p in [d["plan"] for d in decisions]:
        if len(p.inference_keys) > caps["inference_refs"]:
            raise PlanTooLarge(f"inference_refs of {p.ticker}: {len(p.inference_keys)}")
    for p in no_trade:
        if len(p.inference_keys) > caps["reason_refs"]:
            raise PlanTooLarge(f"reason_refs of {p.ticker}: {len(p.inference_keys)}")
    for i in inf_ids:
        if len(inp.inferences[i].fact_keys) > caps["premise_refs"]:
            raise PlanTooLarge(f"premise_refs of {i}")
    for f in fact_ids:
        if len(inp.facts[f].source_keys) > caps["source_ref"]:
            raise PlanTooLarge(f"source_ref of {f}")

    def source_obj(key: str) -> dict:
        s = inp.sources[key]
        out = {"source_id": src_ids[key], "authority": s.authority, "url": s.url}
        if s.name:
            out["name"] = s.name
        out["content_as_of"] = iso(s.content_as_of)
        if s.fetched_at:
            out["fetched_at"] = iso(s.fetched_at)
        return out

    def obs_obj(key: str) -> dict:
        f = inp.facts[key]
        out = {"obs_id": fact_ids[key], "source_ref": [src_ids[s] for s in f.source_keys]}
        if f.topic:
            out["topic"] = f.topic
        out["statement"] = f.statement
        out["values"] = dict(f.values)
        return out

    def inf_obj(key: str) -> dict:
        x = inp.inferences[key]
        out = {"inf_id": inf_ids[key], "premise_refs": [fact_ids[f] for f in x.fact_keys],
               "logic": readable_text(x.logic, fact_ids)}
        if x.conclusion:
            out["conclusion"] = x.conclusion
        out["counter_evidence"] = readable_text(x.counter_evidence, fact_ids)
        if x.confidence is not None:
            out["confidence"] = x.confidence
        return out

    def decision_obj(d: dict) -> dict:
        out = {"decision_id": d["id"], "ticker": d["plan"].ticker, "action": d["action"],
               "target_weight": 0.0 if d["tgt"] == 0 else d["tw"],
               "inference_refs": [inf_ids[k] for k in d["plan"].inference_keys]}
        if d["plan"].risk_check:
            out["risk_check"] = d["plan"].risk_check
        if "funding_for" in d:
            out["funding_for"] = d["funding_for"]
        return out

    def order_obj(d: dict) -> dict:
        o = d["order"]
        detail = (f"target_shares = floor({d['tw']:.6f}×{nav:,.0f} / {d['price']:g} / 1000)×1000 = {d['tgt']:,}"
                  f"；現持 {d['cur']:,} → {o.side} {o.shares:,}")
        return {"ticker": o.ticker, "side": o.side, "shares": o.shares, "decision_ref": d["id"],
                "derivation_detail": detail}

    mv = inp.market_view
    market_view = {"basis_refs": [fact_ids[k] for k in mv.fact_keys], "logic": readable_text(mv.logic, fact_ids),
                   "regime": mv.regime,
                   "stance": mv.stance,
                   "posture": {"net_exposure_intent": intent, "target_cash_pct_range": band},
                   "counter_evidence": readable_text(mv.counter_evidence, fact_ids)}
    if mv.confidence is not None:
        market_view["confidence"] = mv.confidence

    meta = inp.meta
    agent_metadata = {"model_provider": meta.model_provider, "model_version": meta.model_version,
                      "run_started_at": iso(meta.run_started_at), "run_completed_at": iso(meta.run_started_at),
                      "code_version": meta.code_version}
    for k in ("input_tokens", "output_tokens", "tool_use_count"):
        if getattr(meta, k) is not None:
            agent_metadata[k] = getattr(meta, k)

    return {
        "schema_version": "4.3",
        "doc_type": "D-Plan",
        "team_id": dp.team_id,
        "trade_date": dp.trade_date.isoformat(),
        "sources": [source_obj(k) for k in src_ids],
        "observations": [obs_obj(k) for k in fact_ids],
        "market_view": market_view,
        "inferences": [inf_obj(k) for k in inf_ids],
        "decisions": [decision_obj(d) for d in decisions],
        "no_trade_decisions": [{"ticker": p.ticker, "reason_refs": [inf_ids[k] for k in p.inference_keys]}
                               for p in no_trade],
        "orders": [order_obj(d) for d in decisions],
        "agent_metadata": agent_metadata,
    }


def finalize_metadata(doc: dict, completed_at: datetime) -> dict:
    """Stamp run_completed_at just before upload; it must not be later than the server's receipt time."""
    doc["agent_metadata"]["run_completed_at"] = iso(completed_at)
    return doc


def dplan_filename(doc: dict) -> str:
    return f"D-Plan_{doc['team_id']}_{doc['trade_date']}.json"


def write_dplan(doc: dict, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / dplan_filename(doc)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
