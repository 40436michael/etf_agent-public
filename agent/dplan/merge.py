"""Merge Claude's overrides into the anchor (design §5.5): the override is today's target, then mechanical fixes —
add caps, the holdings maximum, the theme groups and the high-beta bucket, the no-trade band and the turnover cap —
and whole lots. Compliance trades and holdings that cannot trade today are never scaled away, and neither a fix nor
an override sells a holding inside its minimum holding period."""
from dataclasses import dataclass

from agent.features.baselines import FEE_MARGIN, GROUP_MARGIN, BaselineContext, lots_for_weights
from agent.llm.decision import Decision

EPS = 1e-9
ANCHOR_MOVE_MIN = 0.001       # the anchor moves a name when it changes it by 0.1 point or more; less is lot rounding


def kept(decision: Decision, current_w: dict[str, float]) -> set[str]:
    """Holdings whose flag Claude answered keep (today's shares) without overriding them."""
    overridden = {o.ticker for o in decision.overrides}
    return {f.ticker for f in decision.flag_responses
            if f.response == "keep" and f.ticker in current_w and f.ticker not in overridden}


def claude_book(anchor: dict[str, float], decision: Decision, current_w: dict[str, float]) -> dict[str, float]:
    """The anchor as Claude left it, before the target-cash scaling: kept names at today's weight, then the
    overrides. The tilt budget is measured on it."""
    return anchor | {c: current_w[c] for c in kept(decision, current_w)} | {o.ticker: o.target_weight
                                                                              for o in decision.overrides}


@dataclass(frozen=True)
class MergeResult:
    intended: dict[str, float]          # anchor with the overrides, scaled to the target cash
    final_weights: dict[str, float]
    target_shares: dict[str, int]
    fixes: tuple[str, ...]
    mechanical_l1: float                # how far the mechanical fixes moved the book from `intended`
    not_executed: tuple[str, ...]       # overrides swallowed by the no-trade band


def merge_decision(ctx: BaselineContext, anchor: dict[str, float], compliance: frozenset[str], decision: Decision,
                   current_w: dict[str, float], turnover_cap: float | None) -> MergeResult:
    """`turnover_cap` None means day 1: no no-trade band and no turnover cap."""
    S = ctx.strategy
    # names held as they are: no close or halted today, or a flag Claude answered keep (outside compliance trades)
    frozen = {c for c in ctx.dp.tradable_shares if c not in ctx.prev_close or c in ctx.halted}
    frozen |= kept(decision, current_w) - compliance
    fixes: list[str] = []
    overrides = []
    young = {c for c in current_w if ctx.holding_days.get(c, 10 ** 6) < S["min_hold_days"] and c not in ctx.thesis_broken}
    for o in decision.overrides:
        if o.ticker not in ctx.prev_close and o.ticker not in ctx.dp.tradable_shares:
            # the packet only offers names with today's close; kept from failing the merge
            fixes.append(f"{o.ticker} has no close for today: not bought")
        elif o.ticker in young and o.ticker not in compliance and o.target_weight < current_w[o.ticker] - EPS:
            frozen.add(o.ticker)     # the gate's E_MIN_HOLD (11/10: 2395, a tail held 4 days, sold to make room)
            fixes.append(f"{o.ticker} held under {S['min_hold_days']} days: not sold")
        else:
            overrides.append(o)
    overridden = {o.ticker for o in overrides}

    intended = dict(anchor)
    for o in overrides:
        intended[o.ticker] = o.target_weight
    for c in frozen:
        intended[c] = current_w.get(c, 0.0)
    fixed_part = sum(w for c, w in intended.items() if c in frozen or c in compliance)
    scalable = {c: w for c, w in intended.items() if c not in frozen and c not in compliance and w > EPS}
    if sum(scalable.values()) > EPS:
        k = max(0.0, 1 - decision.target_cash - fixed_part) / sum(scalable.values())
        for c in scalable:
            intended[c] *= k
    intended = {c: w for c, w in intended.items() if w > EPS}

    final = dict(intended)
    add = S["add_cap"]
    for c, w in sorted(final.items()):
        if c in frozen or c in compliance or w <= current_w.get(c, 0.0) + EPS:
            continue
        cap = add.get(c, add["default"])
        f = ctx.features.get(c)
        if f is not None and (f.vol20 or 0) > S["high_vol"]["vol20"]:
            cap = min(cap, S["high_vol"]["cap"])
        cap *= 1 - FEE_MARGIN
        if w > cap + EPS:
            # the cap limits adding; a holding already above it (weights move with prices) stays where it is
            final[c] = max(cap, current_w.get(c, 0.0))
            fixes.append(f"{c} capped at {final[c]:.2%}")

    mx = S["holdings_target"]["max"]
    droppable = sorted((c for c in final if c not in overridden and c not in compliance and c not in frozen
                        and c not in young), key=lambda c: (final[c], c))
    dropped: set[str] = set()
    while sum(1 for w in final.values() if w > EPS) > mx and droppable:
        c = droppable.pop(0)
        fixes.append(f"{c} dropped: more than {mx} holdings")
        final.pop(c)
        dropped.add(c)
    fixed = frozen | compliance
    fixes += _within_buckets(ctx, decision.regime, final, anchor, current_w, fixed, overridden)

    not_executed: list[str] = []
    if turnover_cap is not None:
        band = S["no_trade_band"]
        for c in sorted(set(final) | set(current_w)):
            if c in frozen or c in compliance:
                continue
            w, w0 = final.get(c, 0.0), current_w.get(c, 0.0)
            if c not in overridden and abs(anchor.get(c, 0.0) - w0) >= ANCHOR_MOVE_MIN:
                continue          # the baseline's own move, banded once already and maybe cut short at its turnover cap
            d = w - w0
            if abs(d) > EPS and abs(d) < band["abs"] and abs(d) < band["rel"] * max(w, EPS):
                final[c] = w0
                if c in overridden:
                    not_executed.append(c)
        # Over the turnover cap, only Claude's changes to the anchor shrink: the anchor's own moves fit its cap and
        # are whole (scaling them too left slivers of the names it sells, and more holdings than the maximum).
        names = (set(final) | set(current_w) | set(anchor)) - frozen - compliance - dropped
        base = {}
        for c in names:
            a, w0 = anchor.get(c, 0.0), current_w.get(c, 0.0)
            base[c] = a if abs(a - w0) >= ANCHOR_MOVE_MIN else w0

        def mixed(k: float) -> dict[str, float]:
            return {c: base[c] + k * (final.get(c, 0.0) - base[c]) for c in names}

        def settle(k: float) -> tuple[dict[str, float], list[str]]:
            w, notes = dict(final) | mixed(k), []
            if k < 1:
                tail_min = S["structure"]["tail_weight"][0]
                for c in [c for c, x in w.items() if current_w.get(c, 0.0) <= EPS and EPS < x < tail_min
                          and abs(x - base.get(c, 0.0)) > EPS]:
                    w[c] = 0.0                   # a sliver of a new position is not worth the cost
                new = sorted((c for c, x in w.items() if x > EPS and current_w.get(c, 0.0) <= EPS
                              and anchor.get(c, 0.0) <= EPS), key=lambda c: (w[c], c))
                for c in new[:max(0, sum(1 for x in w.values() if x > EPS) - mx)]:
                    w[c] = 0.0                   # Claude's partly sold names still count; its new names give way
                    notes.append(f"{c} not bought: more than {mx} holdings after the turnover cap")
            return w, notes

        def traded(w: dict[str, float]) -> float:
            return lot_turnover(ctx, w, compliance)

        total, cap = traded(settle(1.0)[0]), max(turnover_cap, traded(settle(0.0)[0]))
        if total > cap + EPS:
            lo, hi = 0.0, 1.0
            for _ in range(25):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if traded(settle(mid)[0]) <= cap else (lo, mid)
            final, notes = settle(lo)
            fixes.append(f"turnover {total:.1%} over {cap:.1%}: Claude's changes scaled by {lo:.2f}")
            fixes += notes
    # the band put a sale Claude asked for back to today's weight: what still takes a bucket over gives up its growth
    fixes += _within_buckets(ctx, decision.regime, final, current_w, current_w, fixed, overridden)
    final = {c: w for c, w in final.items() if w > EPS}
    l1 = sum(abs(final.get(c, 0.0) - intended.get(c, 0.0)) for c in set(final) | set(intended))
    return MergeResult(intended, final, lots_for_weights(ctx, final), tuple(fixes), l1, tuple(not_executed))


def lot_turnover(ctx: BaselineContext, w: dict[str, float], compliance: frozenset[str]) -> float:
    """The gate's turnover: whole lots, compliance trades aside (scaling weights to the cap left whole lots a third of
    a point over it)."""
    price, cur = ctx.dp.prices_from_pack | ctx.prev_close, ctx.dp.tradable_shares
    shares = lots_for_weights(ctx, {c: x for c, x in w.items() if x > EPS})
    return sum(abs(shares.get(c, 0) - cur.get(c, 0)) * price.get(c, 0.0)
               for c in set(shares) | set(cur) if c not in compliance) / ctx.dp.account.nav_tradable


@dataclass(frozen=True)
class AnchorTurnover:
    used: float                                     # the anchor's own turnover, counted as the merge counts it
    cap: float                                      # today's cap
    anchor_cash: float                              # what the anchor's weights leave in cash
    cash: tuple[tuple[float, float, float, float], ...]  # a cash-only decision: (target, turnover, mechanical l1, cash)


def anchor_turnover(ctx: BaselineContext, anchor: dict[str, float], compliance: frozenset[str],
                    current_w: dict[str, float], cap: float, cash_range: tuple[float, float], regime: str,
                    mode: str) -> AnchorTurnover:
    """How much of today's turnover cap the anchor uses, and what a decision that only moves the cash to each end of
    the range comes to after the merge (2026-11-11 design §3.3): on 11/11 the first two attempts' mechanical fixes were
    14.7% and 8.9% against the 5% limit, and Claude only learned the budget from the failures. The cash is run through
    the merge itself: scaling every name by a few tenths of a point can be swallowed by the no-trade band, and the
    cash left after the merge says so."""
    def cash_only(x: float) -> MergeResult:
        return merge_decision(ctx, anchor, compliance, Decision(mode, regime, x, (), "", None, "mid", (), (), ()),
                              current_w, cap)
    cash = tuple((x, lot_turnover(ctx, m.final_weights, compliance), m.mechanical_l1, 1 - sum(m.final_weights.values()))
                 for x in dict.fromkeys(cash_range) for m in (cash_only(x),))
    return AnchorTurnover(lot_turnover(ctx, anchor, compliance), cap, 1 - sum(anchor.values()), cash)


def _within_buckets(ctx: BaselineContext, regime: str, final: dict[str, float], floor: dict[str, float],
                    current_w: dict[str, float], fixed: set[str], overridden: set[str]) -> list[str]:
    """A theme group or the high-beta bucket over its cap less the lot margin gives up the excess, each name down to
    `floor` at most: the anchor (Claude's part goes, the anchor's own moves stay), or today's weight after the band
    (growth only, so the turnover only shrinks; a bucket left over then has nothing increased, the gate's rule). The
    names Claude did not override go first. 11/10: the anchor left the server group at 19.49% with 8.5% cash after its
    turnover cap, the 3% target cash scaled its moves up, and the group came to 20.2–20.6% in all six attempts."""
    S, F, U = ctx.strategy, ctx.features, ctx.universe
    tail_min = S["structure"]["tail_weight"][0]
    gcap = S["theme_group_cap"]["risk_off" if regime == "risk_off" else "default"] - GROUP_MARGIN
    buckets = [("high beta", [c for c in final if c in F and (F[c].beta_1y_raw or 0) >= S["high_beta_threshold"]],
                S["regimes"][regime]["high_beta_cap"] - GROUP_MARGIN)]
    groups: dict[str, list[str]] = {}
    for c in final:
        if c != S["tsmc_code"] and c in U:
            groups.setdefault(U[c].theme_group, []).append(c)
    buckets += [(g, names, gcap) for g, names in sorted(groups.items())]
    notes = []
    for label, names, cap in buckets:
        before = sum(final[c] for c in names)
        excess = before - cap
        if excess <= EPS:
            continue
        cuttable = [c for c in names if c not in fixed and final[c] > floor.get(c, 0.0) + EPS]
        for c in sorted(cuttable, key=lambda c: (c in overridden, floor.get(c, 0.0) - final[c], c)):
            if excess <= EPS:
                break
            cut = min(excess, final[c] - floor.get(c, 0.0))
            final[c] -= cut
            excess -= cut
            if current_w.get(c, 0.0) <= EPS < final[c] < tail_min - EPS:
                excess -= final[c]               # a sliver of a new position is not worth the cost
                final[c] = 0.0
                notes.append(f"{c} not bought: {label} over its cap")
        after = sum(final[c] for c in names)
        if after < before - EPS:
            notes.append(f"{label} at {before:.2%} over {cap:.2%}: cut to {after:.2%}")
    return notes
