"""Three compliant baseline portfolios, one per regime (design §6.4). The program-version D-Plan is the
baseline of the suggested regime; Plan 2's LLM tilts away from one of them within a budget.

Construction: TSMC at the regime midpoint → defensive pool (lowest beta, liquid) → 10–12 core names
weighted by score ÷ volatility inside 3–9% → 1% tail names up to 22 holdings → group, high-beta, beta and
Active Share adjustments → trading rules against current holdings → whole lots.
"""
import math
from dataclasses import dataclass
from datetime import date

from agent.features.factors import StockFeatures
from agent.ingest.datapack import DataPack
from agent.risk.active_share import EtfTop, fix_active_share
from agent.risk.simulate import derive_orders, lots_for_weight, simulate
from agent.universe import StockInfo

REGIMES = ("risk_on", "neutral", "risk_off")
DEFENSIVE_GROUPS = ("金融", "電信與公用")
DEFENSIVE_COUNT = {"risk_on": 0, "neutral": 2, "risk_off": 4}
TARGET_COUNT = 22
TAIL_WEIGHT = 0.01
TAIL_HIGH_BETA_BUDGET = 0.05     # keep most of the high-beta allowance for core names
GROUP_MARGIN = 0.005             # room for lot rounding under the group and high-beta caps
LEFTOVER_TOL = 0.005             # the lag ideal's weights plus its cash may miss 100% by this much (spec §3.1)
FEE_MARGIN = 0.003               # relative headroom under weight caps for fees and taxes
CASH_MARGIN = 0.003              # nearest-lot rounding of buys can eat this much of the cash floor (costs on top)
LOT_CASH_TOL = 0.0005            # whole lots: the cash this far over the gate's floor
LOT_TURNOVER_TOL = 0.001         # whole lots: the turnover at most this far over its cap (half the gate's tolerance)
EPS = 1e-9


@dataclass(frozen=True)
class BaselineContext:
    dp: DataPack
    prev_close: dict[str, float]
    features: dict[str, StockFeatures]
    universe: dict[str, StockInfo]
    strategy: dict
    rules: dict
    holding_days: dict[str, int]
    thesis_broken: set[str]
    etfs: list[EtfTop]
    trade_date: date
    is_day1: bool
    regime_changed: bool
    fail_closed: bool
    drawdown: float
    exclude: frozenset[str] = frozenset()     # never bought today (day 1: names that ran up in the last 5 days)
    halted: frozenset[str] = frozenset()      # 停止交易 on the trade date: neither bought nor sold
    rebuild: bool = False                     # the lag mode's one-time rebuild day (11/3 offense §3.2)


@dataclass(frozen=True)
class Baseline:
    regime: str
    target_shares: dict[str, int]
    weights: dict[str, float]
    roles: dict[str, str]
    ranks: dict[str, int]
    est_cash_ratio: float
    beta: float
    high_beta_weight: float
    defensive_weight: float
    ai_weight: float
    compliance: frozenset[str]
    notes: tuple[str, ...]


def _fill(raw: dict[str, float], budget: float, lo: float, hi: dict[str, float]) -> dict[str, float]:
    """Spread `budget` in proportion to `raw` within [lo, hi[c]]; once clipped, a name stays clipped. When that
    overspends (a name pinned at its cap before the others were lifted to the floor: the lag mode's narrow 7–9% core
    band, review E), find instead the one multiplier m with sum(clip(m × raw)) = budget."""
    w = _fill_greedy(raw, budget, lo, hi)
    if abs(sum(w.values()) - budget) <= EPS or not raw:
        return w
    base = raw if any(raw[c] > 0 for c in raw) else {c: 1.0 for c in raw}

    def clip(m: float) -> dict[str, float]:
        return {c: min(hi[c], max(lo, m * base[c])) for c in raw}

    top = max(hi[c] / base[c] for c in raw if base[c] > 0)
    if not sum(clip(0.0).values()) <= budget <= sum(clip(top).values()):
        return w                                     # no allocation inside the bounds spends exactly the budget
    a, b = 0.0, top
    for _ in range(100):
        m = (a + b) / 2
        a, b = (m, b) if sum(clip(m).values()) < budget else (a, m)
    return clip((a + b) / 2)


def _fill_greedy(raw: dict[str, float], budget: float, lo: float, hi: dict[str, float]) -> dict[str, float]:
    fixed: dict[str, float] = {}
    while True:
        free = [c for c in raw if c not in fixed]
        if not free:
            return fixed
        rem = budget - sum(fixed.values())
        tot = sum(raw[c] for c in free)
        w = {c: rem * (raw[c] / tot if tot > 0 else 1 / len(free)) for c in free}
        over = [c for c in free if w[c] > hi[c] + EPS]
        if over:
            fixed |= {c: hi[c] for c in over}
            continue
        under = [c for c in free if w[c] < lo - EPS]
        if under:
            fixed |= {c: lo for c in under}
            continue
        return fixed | w


class _Builder:
    def __init__(self, ctx: BaselineContext, regime: str):
        self.ctx, self.regime = ctx, regime
        s = ctx.strategy
        self.S, self.F, self.U, self.px = s, ctx.features, ctx.universe, ctx.prev_close
        self.nav = ctx.dp.account.nav_tradable
        self.current = ctx.dp.tradable_shares
        self.value = {c: 0.0 for c in self.current} | ctx.dp.prices_from_pack | self.px     # valued as the gate does
        self.w0 = {c: n * self.value[c] / self.nav for c, n in self.current.items()}
        # no exchange close, or halted on the trade date: cannot trade today
        self.frozen = {c for c in self.current if c not in self.px or c in ctx.halted}
        self.held = set(self.current)
        self.tsmc = s["tsmc_code"]
        self.tail = s["structure"].get("tail_fixed", TAIL_WEIGHT)       # 0.8% in the lag mode, to fund the cores
        self.key = "risk_off" if ctx.drawdown >= s["drawdown"]["stage2_dd"] else regime
        self.reg = s["regimes"][self.key]
        self.notes: list[str] = []
        ai = [c for c, info in self.U.items() if info.is_ai and c != self.tsmc and self._ok(c)]
        self.ranked = sorted(ai, key=lambda c: (-self.F[c].scores[regime], c))
        self.ranks = {c: i + 1 for i, c in enumerate(self.ranked)}
        self.knife: set[str] = set()
        if self.key == "risk_off":
            r20 = {c: self.F[c].ret20 for c in ai if self.F[c].ret20 is not None}
            n = int(len(r20) * s["filters"]["risk_off_no_add_20d_bottom_pct"])
            self.knife = set(sorted(r20, key=lambda c: (r20[c], c))[:n])

    def _ok(self, c: str) -> bool:
        return c in self.F and c in self.px and self.F[c].prev_close is not None

    def _adv(self, c: str) -> float:
        return self.F[c].adv20 or 0.0

    def _hb(self, c: str) -> bool:
        return (self.F[c].beta_1y_raw or 0.0) >= self.S["high_beta_threshold"]

    def _group_cap(self) -> float:
        return self.S["theme_group_cap"]["risk_off" if self.key == "risk_off" else "default"]

    def _buyable(self, c: str) -> bool:
        # a holding whose thesis broke is sold (design §6.4), so it is never a target either
        if c in self.knife or c in self.ctx.exclude or c in self.ctx.halted or c in self.ctx.thesis_broken:
            return False
        if c not in self.held and self.F[c].limit_up_days_5 >= self.S["filters"]["no_new_buy_limit_up_days_5d"]:
            return False
        return self._adv(c) >= self.S["liquidity"]["any_min_ntd"]

    # ---- ideal portfolio -------------------------------------------------------------------------
    def ideal(self) -> tuple[dict[str, float], dict[str, str]]:
        s, reg, st = self.S, self.reg, self.S["structure"]
        weights = {self.tsmc: sum(reg["tsmc"]) / 2}
        roles = {self.tsmc: "tsmc"}
        n_def = DEFENSIVE_COUNT[self.key] if reg["defensive_min"] > 0 else 0
        pool = [c for c, info in self.U.items()
                if not info.is_ai and self._ok(c) and self.F[c].beta_1y_raw is not None
                and (info.theme_group in DEFENSIVE_GROUPS or self.F[c].beta_1y_raw <= s["defensive_beta_max"])
                and self._adv(c) >= s["liquidity"]["any_min_ntd"] and c not in self.ctx.thesis_broken]
        pool.sort(key=lambda c: (c not in self.held, self.F[c].beta_1y_raw, c))
        defensive = []
        if n_def:
            per_name = reg["defensive_min"] / n_def
            per_group = max(1, int((self._group_cap() - GROUP_MARGIN) / per_name + EPS))
            for c in pool:
                if len(defensive) == n_def:
                    break
                if sum(1 for d in defensive if self.U[d].theme_group == self.U[c].theme_group) < per_group:
                    defensive.append(c)
        for c in defensive:
            weights[c], roles[c] = reg["defensive_min"] / n_def, "defensive"
        cash = sum(reg["cash"]) / 2
        if self.key == "risk_off" and self.ctx.drawdown >= s["drawdown"]["stage1_dd"]:
            cash = s["drawdown"]["stage1_cash_max"]
            self.notes.append(f"drawdown {self.ctx.drawdown:.1%}: cash raised to {cash:.0%}")

        eligible = [c for c in self.ranked if self.F[c].scores[self.regime] > 0
                    and self._adv(c) >= s["liquidity"]["core_min_ntd"] and self._buyable(c)]
        order = self._held_cores_first(eligible)
        banned: set[str] = set()          # dropped by a group or high-beta cap: the next-ranked name takes the slot
        for _ in range(len(eligible) + 1):
            core = self._pick_core([c for c in order if c not in banned], weights, max(st["core_count"]))
            tails = self._tails(core, TARGET_COUNT - 1 - len(defensive) - len(core), weights)
            fixed = dict(weights) | dict.fromkeys(tails, self.tail)
            kept, core_w = self._core_weights(core, 1 - cash - sum(fixed.values()), fixed)
            if len(kept) == len(core):
                break
            banned |= set(core) - set(kept)
        for c in tails:
            weights[c], roles[c] = self.tail, "tail"
        for c, w in core_w.items():
            weights[c], roles[c] = w, "core"
        weights = self._beta_adjust(weights, roles)
        if st.get("fill_leftover"):
            weights = self._fill_leftover(weights, roles, cash, eligible)
        if self.ctx.etfs:
            candidates = [c for c in self.ranked if c not in self.ctx.thesis_broken] + [c for c in pool if c not in self.ranked]
            weights, swaps = fix_active_share(weights, candidates, self.ctx.etfs, s["active_share"])
            self.notes += swaps
            for c, w in weights.items():
                roles.setdefault(c, "core" if w >= st["core_weight"][0] - EPS else "tail")
        return weights, roles

    def _fill_leftover(self, weights: dict[str, float], roles: dict[str, str], cash: float,
                       eligible: list[str]) -> dict[str, float]:
        """The lag mode spends its whole budget (spec §3.1): what capped cores leave goes to TSMC up to its range, then
        to the eligible names best-ranked first within every cap — a name already in the book (a tail, a core under its
        cap) grows, a new one joins while the count allows — and only then stays in cash, with a note saying why
        (11/4: the eligible names were nearly all tails at 0.8%, and 4% sat in cash)."""
        s, st = self.S, self.S["structure"]
        left = 1 - cash - sum(weights.values())
        if left <= LEFTOVER_TOL:
            return weights
        top = min(self.reg["tsmc"][1], s["add_cap"].get(self.tsmc, s["add_cap"]["default"]))
        add = max(0.0, min(left, top - weights.get(self.tsmc, 0.0)))
        if add > 0:
            weights[self.tsmc] = weights.get(self.tsmc, 0.0) + add
            left -= add
        gcap = self._group_cap() - GROUP_MARGIN
        hb_cap = self.reg["high_beta_cap"] - GROUP_MARGIN
        count = sum(1 for w in weights.values() if w > EPS)
        for c in eligible:
            if left <= LEFTOVER_TOL:
                break
            have = weights.get(c, 0.0)
            if have <= EPS and count >= s["holdings_target"]["max"]:
                continue
            hi = min(s["high_vol"]["cap"] if (self.F[c].vol20 or 0) > s["high_vol"]["vol20"] else st["core_weight"][1],
                     s["add_cap"]["default"])
            room = gcap - self._group_use(weights).get(self.U[c].theme_group, 0.0)
            if self._hb(c):
                room = min(room, hb_cap - sum(x for d, x in weights.items() if d != self.tsmc and self._hb(d)))
            w = min(left, hi - have, room)
            if w < st["tail_weight"][0] - EPS:
                continue
            weights[c] = have + w
            roles[c] = "core" if weights[c] >= st["core_weight"][0] - EPS else "tail"
            left -= w
            if have > EPS:
                self.notes.append(f"{c} raised to {weights[c]:.1%}: capped cores left budget")
            else:
                count += 1
                self.notes.append(f"{c} added at {w:.1%}: capped cores left budget")
        if left > LEFTOVER_TOL:
            self.notes.append(f"{left:.1%} left in cash: no name can take it (caps)")
        return weights

    def _group_use(self, weights: dict[str, float]) -> dict[str, float]:
        used: dict[str, float] = {}
        for c, x in weights.items():
            if c != self.tsmc:
                used[self.U[c].theme_group] = used.get(self.U[c].theme_group, 0.0) + x
        return used

    def _held_cores_first(self, eligible: list[str]) -> list[str]:
        """The lag mode on an ordinary day picks the eligible holdings of at least `min_weight` ranked within
        `max_rank` first, by rank, then the new names (2026-11-11 design §3.2): the 1-2 rank swaps around the 9th place
        had swapped cores every day, and names of one group (2376, 2059, 4938) took each other's group room."""
        keep = self.S["structure"].get("core_keep")
        if not keep or self.ctx.rebuild:
            return eligible
        held = [c for c in eligible
                if self.w0.get(c, 0.0) >= keep["min_weight"] - EPS and self.ranks[c] <= keep["max_rank"]]
        return held + [c for c in eligible if c not in held]

    def _pick_core(self, eligible: list[str], base: dict[str, float], n: int) -> list[str]:
        """Best-ranked names while their group and the high-beta bucket can still give each the core floor."""
        lo, gcap = self.S["structure"]["core_weight"][0], self._group_cap() - GROUP_MARGIN
        used = self._group_use(base)
        hb_room = (self.reg["high_beta_cap"] - GROUP_MARGIN - TAIL_HIGH_BETA_BUDGET
                   - sum(x for c, x in base.items() if c != self.tsmc and self._hb(c)))
        out = []
        for c in eligible:
            if len(out) == n:
                break
            g = self.U[c].theme_group
            if used.get(g, 0.0) + lo > gcap + EPS or (self._hb(c) and hb_room < lo - EPS):
                continue
            if self._hb(c):
                hb_room -= lo
            used[g] = used.get(g, 0.0) + lo
            out.append(c)
        return out

    def _tails(self, core: list[str], n: int, base: dict[str, float]) -> list[str]:
        st = self.S["structure"]
        gcap = self._group_cap() - GROUP_MARGIN
        used = self._group_use(base | dict.fromkeys(core, st["core_weight"][0]))
        out, hb = [], 0.0
        for c in self.ranked:
            if len(out) >= n:
                break
            if c in core or not self._buyable(c) or (self.F[c].lot_pct_nav or 1.0) > st["tail_max_lot_pct"]:
                continue
            g = self.U[c].theme_group
            if used.get(g, 0.0) + self.tail > gcap + EPS:
                continue
            if self._hb(c):
                if hb + self.tail > TAIL_HIGH_BETA_BUDGET + EPS:
                    continue
                hb += self.tail
            used[g] = used.get(g, 0.0) + self.tail
            out.append(c)
        return out

    def _core_weights(self, core: list[str], budget: float, fixed: dict[str, float]):
        s, st = self.S, self.S["structure"]
        lo = st["core_weight"][0]
        core = list(core)
        while core and budget < len(core) * lo:
            self.notes.append(f"core {core[-1]} dropped: budget {budget:.1%} too small")
            core.pop()
        raw = {c: max(self.F[c].scores[self.regime], 0.0) / (self.F[c].vol20 or 0.4) for c in core}
        hi = {c: min(s["high_vol"]["cap"] if (self.F[c].vol20 or 0) > s["high_vol"]["vol20"] else st["core_weight"][1],
                     s["add_cap"]["default"]) for c in core}
        gcap = self._group_cap() - GROUP_MARGIN
        hb_cap = self.reg["high_beta_cap"] - GROUP_MARGIN
        others = {c: x for c, x in fixed.items() if c != self.tsmc}

        def squeeze(members: list[str], room: float) -> None:
            """Cap a bucket's members so they share `room`, each at least the floor; if even the floors do not fit,
            the worst-ranked member leaves the core (the caller refills the slot from the next-ranked name)."""
            members = sorted(members, key=lambda c: self.ranks.get(c, 10 ** 6))
            while members and len(members) * lo > room + EPS:
                c = members.pop()
                core.remove(c)
                raw.pop(c)
                hi.pop(c)
                self.notes.append(f"core {c} dropped by group or high-beta cap")
            if members:
                share = _fill({c: raw[c] for c in members}, room, lo, {c: hi[c] for c in members})
                for c in members:
                    hi[c] = min(hi[c], share[c])

        w = _fill(raw, budget, lo, hi) if core else {}
        for _ in range(2 * len(core) + 2):
            changed = False
            for g in sorted({self.U[c].theme_group for c in core}):
                members = [c for c in core if self.U[c].theme_group == g]
                room = gcap - sum(x for c, x in others.items() if self.U[c].theme_group == g)
                if sum(w[c] for c in members) > room + EPS:
                    squeeze(members, room)
                    changed = True
            hb_core = [c for c in core if self._hb(c)]
            room = hb_cap - sum(x for c, x in others.items() if self._hb(c))
            if hb_core and sum(w[c] for c in hb_core) > room + EPS:
                squeeze(hb_core, room)
                changed = True
            if not changed:
                break
            w = _fill(raw, budget, lo, hi) if core else {}
        return core, w

    def _beta_adjust(self, weights: dict[str, float], roles: dict[str, str]) -> dict[str, float]:
        """Move weight between core and the defensive pool (and cash) toward the regime's beta range; no swaps. The lag
        mode sets no beta target (None): nothing moves."""
        if self.reg["beta"] is None:
            return weights
        lo_b, hi_b = self.reg["beta"]
        beta = lambda c: self.F[c].beta if self.F[c].beta is not None else 1.0   # noqa: E731
        port = sum(w * beta(c) for c, w in weights.items())
        core = [c for c in weights if roles.get(c) == "core"]
        defensive = [c for c in weights if roles.get(c) == "defensive"]
        if port > hi_b + EPS and core and defensive:
            core_w, def_w = sum(weights[c] for c in core), sum(weights[c] for c in defensive)
            spread = sum(weights[c] * beta(c) for c in core) / core_w - sum(weights[c] * beta(c) for c in defensive) / def_w
            shift = min((port - hi_b) / max(spread, 0.1), 0.10, core_w - len(core) * self.S["structure"]["core_weight"][0])
            gcap = self._group_cap() - GROUP_MARGIN
            for c in defensive:     # each defensive name gets shift / n; its group must stay under the cap
                g = self.U[c].theme_group
                in_group = [d for d in defensive if self.U[d].theme_group == g]
                used = sum(w for d, w in weights.items() if d != self.tsmc and self.U[d].theme_group == g)
                shift = min(shift, (gcap - used) * len(defensive) / len(in_group))
            if shift > 0:
                for c in core:
                    weights[c] -= shift * weights[c] / core_w
                for c in defensive:
                    weights[c] += shift / len(defensive)
                self.notes.append(f"beta {port:.2f} above {hi_b}: {shift:.1%} moved from core to defensive")
        return weights

    # ---- trading rules ---------------------------------------------------------------------------
    def trade(self, ideal: dict[str, float], roles: dict[str, str]) -> tuple[dict[str, float], set[str]]:
        s, r, ctx = self.S, self.ctx.rules, self.ctx
        caps = r["weight_cap"]
        compliance = {c for c, w in self.w0.items() if w > caps.get(c, caps["default"]) + EPS and c not in self.frozen}
        passive = set(compliance)
        last = last_days(ctx.trade_date, r, s)
        if ctx.is_day1:
            final = dict(ideal)
        elif last:
            final = dict(self.w0)
            self.notes.append("last trading days: compliance trades only")
        else:
            final = self._respect_buckets(self._rebalance(ideal, roles), roles)
        if not ctx.is_day1:
            compliance |= self._restore_count(final)
        moved, notes = final, list(self.notes)
        final = self._settle(dict(moved), compliance, passive, last)
        if ctx.rebuild and not last and not self._fits_cash_band(final):
            settled = list(self.notes)
            shrunk, m = self._shrink_rebuild(moved, notes, passive, set(compliance))
            if shrunk is None:
                self.notes = settled + ["rebuild: no share of half the move or more fits the gate (cash band, "
                                        "holdings, groups): not shrunk"]
            else:
                final = shrunk
        return final, compliance

    def _stays(self, c: str) -> bool:
        """Still held after the day's compliance trades: an off-list name that can trade is sold by _settle."""
        return c in self.U or c in self.frozen

    def _restore_count(self, final: dict[str, float]) -> set[str]:
        """Below the gate's 21 holdings before trading (a rebuild whose new buys went unfilled), the count must come
        back whatever else happens, in the version and in the hold version (today's book with the compliance trades)
        alike. The names the version already buys become compliance trades first, the smallest first; then the
        best-ranked buyable names not held join as whole tails, compliance trades outside the turnover cap and the
        buffer scaling, where their group and the high-beta bucket have room, until both hold 21 (the version at most
        24). Names sold today do not count (an off-list name). On a day the active ETF data is missing, only a book
        below the contest's 20 is filled: no new names otherwise (11/3: the hold version had 11 names; review 2 N2,
        N3; review 3 P2 and its open points 4, 5)."""
        lo, hi = self.S["holdings_target"]["min"], self.S["holdings_target"]["max"]
        kept = sum(1 for c, w in self.w0.items() if w > EPS and self._stays(c))
        if kept >= (self.ctx.rules["holdings"]["min"] if self.ctx.fail_closed else lo):
            return set()
        bought = sorted((c for c, w in final.items() if w > EPS and self.w0.get(c, 0.0) <= EPS and c in self.U),
                        key=lambda c: (final[c], c))
        added = set(bought[:max(0, lo - kept)])
        count = sum(1 for c, w in final.items() if self._holds(c, w))
        for c in self.ranked:
            if (kept + len(added) >= lo and count >= lo) or count >= hi:
                break
            if (final.get(c, 0.0) > EPS or self.w0.get(c, 0.0) > EPS or not self._buyable(c)
                    or not self._tail_fits(final, c)):
                continue
            final[c] = self.tail
            added.add(c)
            count += 1
        if added:
            self.notes.append(f"holdings below the gate's {lo}: {', '.join(sorted(added))} bought as compliance trades "
                              "(outside the turnover cap)")
        return added

    def _settle(self, final: dict[str, float], compliance: set[str], passive: set[str], last: bool) -> dict[str, float]:
        """Passive-overweight trims, off-list sales, then the settlement buffer (compliance names are not scaled)."""
        trim_to = self.S["passive_trim_to"]
        for c in sorted(passive):
            final[c] = min(final.get(c, self.w0[c]), trim_to.get(c, trim_to["default"]))
            self.notes.append(f"{c} passive overweight {self.w0[c]:.1%}: trimmed to {final[c]:.1%}")
        for c in sorted(c for c in self.w0 if c not in self.U and c not in self.frozen):
            final[c] = 0.0                           # outside the 150-stock list: sold like a compliance trade
            compliance.add(c)
            self.notes.append(f"{c} is not in the stock list: sold")
        if not self.ctx.is_day1 and not last:
            final = self._cash_floor(final, compliance)
        return final

    def _fits_cash_band(self, final: dict[str, float]) -> bool:
        """Below the gate's cash ceiling, min(23%, 25% − 10% × turnover): the worst case (buys limit-down, sells
        limit-up) still leaves cash under the 25% maximum. The floor is _cash_floor's."""
        cb, gross = self.S["cash_buffer"], sum(abs(final.get(c, 0.0) - self.w0.get(c, 0.0)) for c in set(final) | set(self.w0))
        ceil = min(cb["ceil_max"], self.ctx.rules["cash_ratio"]["max"] - cb["ceil_trade_mult"] * gross)
        return 1 - sum(final.values()) <= ceil - CASH_MARGIN

    def _shrink_rebuild(self, moved: dict[str, float], notes: list[str], passive: set[str],
                        compliance: set[str]) -> tuple[dict[str, float] | None, float]:
        """A rebuild the cash band cannot hold in one day (over ~120% of turnover: the floor rises and the ceiling
        falls by 10% of it each) does the largest share m that fits: the exits sold whole, m of their weight, and the
        new names bought whole, m of theirs, the names kept moving m of the way. Whole names, not every name scaled
        (the 80% cap left slivers of the old names and no room for the new). The exits go crowded first: those in a
        group (or the high-beta bucket) that would break its cap if they stayed, then the worst-ranked (review 3 P1).
        A new name joins only where its group and the high-beta bucket have room; the next new names (or the next
        exits) take the count to 22, one over the gate's floor like the full rebuild (review 2 N1, review 3 open 1). A
        share fits when the cash band, 21–24 holdings and every group and the high-beta bucket that grows all hold;
        m is found from the top down, so a feasible share above an infeasible one is not missed (review 3 open 2). A
        holding whose thesis broke is sold whatever m (N4). Under half the move is not worth the one rebuild: None,
        and the gate sends the ordinary lag version instead (review B)."""
        w0, rank = self.w0, lambda c: (self.ranks.get(c, 10 ** 6), c)
        leaving = [c for c in w0 if moved.get(c, 0.0) <= EPS < w0[c] and c not in passive and c in self.U]
        broken = {c for c in leaving if c in self.ctx.thesis_broken}
        lo_n, hi_n = self.S["holdings_target"]["min"], self.S["holdings_target"]["max"]
        gcap, hbcap = self._group_cap() - GROUP_MARGIN, self.reg["high_beta_cap"] - GROUP_MARGIN

        def group_of(c: str) -> str | None:
            return self.U[c].theme_group if c != self.tsmc and c in self.U else None

        def is_hb(c: str) -> bool:
            return c in self.F and self._hb(c)

        stay = {c: (w0[c] if c in leaving else moved.get(c, 0.0)) for c in set(w0) | set(moved)}
        crowded = {g for g in {group_of(c) for c in leaving} - {None}
                   if sum(w for c, w in stay.items() if group_of(c) == g) > gcap + EPS}
        hb_crowded = sum(w for c, w in stay.items() if is_hb(c)) > hbcap + EPS
        exits = sorted((c for c in leaving if c not in broken),
                       key=lambda c: (not (group_of(c) in crowded or hb_crowded and is_hb(c)), -rank(c)[0], c))
        new = sorted((c for c in moved if moved[c] > EPS and w0.get(c, 0.0) <= EPS and c not in compliance), key=rank)

        def room(out: dict[str, float], c: str) -> bool:
            group = sum(w for x, w in out.items() if group_of(x) == group_of(c))
            hb = sum(w for x, w in out.items() if is_hb(x))
            return group + moved[c] <= gcap + EPS and (not is_hb(c) or hb + moved[c] <= hbcap + EPS)

        def count(out: dict[str, float]) -> int:
            return sum(1 for c, w in out.items() if w > EPS and self._stays(c))

        def at(m: float) -> dict[str, float]:
            out = {c: moved.get(c, 0.0) if c in compliance else w0.get(c, 0.0) + m * (moved.get(c, 0.0) - w0.get(c, 0.0))
                   for c in set(w0) | set(moved) if c not in exits and c not in new}
            out |= {c: 0.0 for c in broken}
            room_w = m * sum(w0[c] for c in exits)
            for c in exits:                          # crowded, then worst first, whole, m of their weight
                if w0[c] > room_w + EPS:
                    break
                room_w -= w0[c]
                out[c] = 0.0
            out |= {c: w0[c] for c in exits if c not in out}
            room_w = m * sum(moved[c] for c in new)
            for c in new:                            # best first, whole, m of their weight, where there is room
                if moved[c] > room_w + EPS:
                    break
                if room(out, c):
                    room_w -= moved[c]
                    out[c] = moved[c]
            for c in new:                            # the count to 22, inside 21–24
                if count(out) >= lo_n + 1:
                    break
                if out.get(c, 0.0) <= EPS and room(out, c):
                    out[c] = moved[c]
            for c in exits:
                if count(out) <= hi_n:
                    break
                out[c] = 0.0
            self.notes = list(notes)
            return self._settle(out, set(compliance), passive, False)

        def fits(final: dict[str, float]) -> bool:
            """The gate's own tests, at the internal margins: the cash band, the count, and every group or the
            high-beta bucket that grows staying under its cap."""
            if not (self._fits_cash_band(final) and lo_n <= count(final) <= hi_n):
                return False
            grows = {c for c, w in final.items() if w > w0.get(c, 0.0) + EPS}
            use: dict[str, float] = {}
            for c, w in final.items():
                if group_of(c):
                    use[group_of(c)] = use.get(group_of(c), 0.0) + w
            if any(use[g] > gcap + EPS for g in {group_of(c) for c in grows} - {None}):
                return False
            return not any(is_hb(c) for c in grows) or sum(w for c, w in final.items() if is_hb(c)) <= hbcap + EPS

        top = next((m / 20 for m in range(20, 9, -1) if fits(at(m / 20))), None)    # 100%, 95%, … 50%
        if top is None:
            return None, 0.0
        lo, hi = top, min(1.0, top + 0.05)
        for _ in range(20):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if fits(at(m)) else (lo, m)

        def moves(final: dict[str, float]) -> float:     # the rebuild's own move: compliance trims and sales aside
            return sum(abs(final.get(c, 0.0) - w0.get(c, 0.0)) for c in set(w0) | set(final) if c not in passive and c in self.U)
        need, final = moves(moved), at(lo)
        done = moves(final)
        self.notes.append(f"rebuild scaled to fit the gate's cash band ({math.floor(lo * 100)}% of the move): "
                          f"{done:.1%} of the {need:.1%} needed, {need - done:.1%} left for later days")
        return final, lo

    def _rebalance(self, ideal: dict[str, float], roles: dict[str, str]) -> dict[str, float]:
        """On the lag mode's rebuild day the book moves all the way to the ideal: no partial move, a holding the ideal
        drops is sold whatever its rank, the 5-day minimum hold and the buy-rank filter are off, and the cap is the
        rebuild's (scaled down to it, with a note, if the move needs more)."""
        s, st, ctx = self.S, self.S["structure"], self.ctx
        band = s["no_trade_band"]
        move = 1.0 if ctx.rebuild else s["partial_move"]
        # lag mode: cash above the range (the rebuild's settlement buffer) goes back in; every name below its target
        # is bought all the way, however small its gap (review C: the band would otherwise strand it for good; 11/4
        # acceptance: a trigger at the range plus the band's 1.5 points left 4.24% in cash, each gap inside the band)
        refill = st.get("refill_cash") and 1 - sum(self.w0.values()) > self.reg["cash"][1]
        final: dict[str, float] = {}
        for c, w0 in self.w0.items():
            if c in self.frozen or c not in self.U:      # off-list names are sold later, outside the turnover cap
                final[c] = w0
                continue
            tgt = ideal.get(c)
            young = (ctx.holding_days.get(c, 10 ** 6) < s["min_hold_days"] and c not in ctx.thesis_broken
                     and not ctx.rebuild)
            if tgt is None:
                weak = (ctx.rebuild or c in ctx.thesis_broken or self.ranks.get(c, 10 ** 6) > st["sell_rank_min"]
                        or c not in self.ranks)
                final[c] = w0 if young or not weak else 0.0
                continue
            d = tgt - w0
            if refill and d > 0:
                final[c] = tgt
            elif not ctx.rebuild and abs(d) < band["abs"] and abs(d) < band["rel"] * max(tgt, EPS):
                final[c] = w0                        # the rebuild lands on the ideal: a name left above it can tip a group
            else:
                final[c] = w0 + move * d
            if young:
                final[c] = max(final[c], w0)
        if not ctx.fail_closed:
            for c, tgt in ideal.items():
                if c in self.w0:
                    continue
                if not ctx.rebuild and roles.get(c) != "defensive" and self.ranks.get(c, 10 ** 6) > st["buy_rank_max"]:
                    continue
                final[c] = tgt
        cap = turnover_cap(s, self.key, ctx.trade_date, ctx.regime_changed, ctx.rebuild, False)
        # the rebuild day keeps the holdings maximum: its new buys leave the count on the day only when they fill, and
        # with 22 holdings 3 of 9 unfilled made 19, under the contest's 20 (11/4 acceptance); 24 takes 4
        lo = s["holdings_target"]["max" if ctx.rebuild else "min"]
        moved, keep = final, set()
        while True:                                  # the count after the cap, in whole lots
            final = self._within_cap(moved, keep, cap)
            n = sum(1 for c, w in final.items() if self._holds(c, w))
            if ctx.fail_closed or n >= lo:
                break
            buffer = n >= s["holdings_target"]["min"]
            c = next((c for c in self._count_tails(moved, buffer) if self._tail_fits(moved, c)), None)
            if c is None:
                break
            moved[c] = self.tail
            keep.add(c)
            self.notes.append(f"{c} {'kept' if c in self.w0 else 'added'} as a tail name to keep {lo} holdings")
        total = sum(abs(moved.get(c, 0.0) - self.w0.get(c, 0.0)) for c in set(moved) | set(self.w0))
        if ctx.rebuild:
            self.notes.append(f"rebuild: turnover {total:.1%} needed")
            if total > cap + EPS:
                self.notes.append(f"rebuild scaled to {cap:.0%}: {total - cap:.1%} left for later days")
        if total > cap + EPS:
            self.notes.append(f"turnover {total:.1%} scaled to {cap:.0%}")
        return final

    def _within_cap(self, moved: dict[str, float], keep: set[str], cap: float) -> dict[str, float]:
        """The day's moves scaled to the turnover cap. The tails that keep the count stay whole inside the cap (the
        lag tail is 0.8%, the sliver floor too: any scaling dropped them, and the version held 15 names, 11/4
        acceptance); a new position scaled to a sliver is not worth the cost."""
        deltas = {c: moved.get(c, 0.0) - self.w0.get(c, 0.0) for c in set(moved) | set(self.w0)}
        total = sum(abs(d) for d in deltas.values())
        if total <= cap + EPS:
            return dict(moved)
        fixed = sum(abs(deltas[c]) for c in keep)
        k = max(0.0, cap - fixed) / max(total - fixed, EPS)
        out = {c: moved[c] if c in keep else self.w0.get(c, 0.0) + k * d for c, d in deltas.items()}
        for c in [c for c in out if c not in self.w0 and c not in keep and out[c] < self.S["structure"]["tail_weight"][0]]:
            out[c] = 0.0
        return out

    def _count_tails(self, moved: dict[str, float], buffer: bool) -> list[str]:
        """The names that can keep the count as a tail, best-ranked first. `buffer`: the rebuild day over 21, where a
        tail is only a buffer for unfilled buys. A holding the rebuild sells out comes first (a sale cut to a tail
        needs no fill), one an ordinary day keeps (ranked within sell_rank_min) before one it sells the next day; a new
        name only while an ordinary day keeps it (11/4 acceptance: two tails ranked past it, bought, were sold the next
        day; every name ranked within it had a broken thesis, the holdings 1216, 3045 and 4904 not)."""
        new = [c for c in self.ranked if c not in moved and self._buyable(c)]
        if not buffer:
            return new
        keep_rank = self.S["structure"]["sell_rank_min"]
        held = sorted((c for c in self.w0 if moved.get(c, 0.0) <= EPS and c in self.U and self._ok(c)
                       and self._buyable(c)), key=lambda c: (self.ranks.get(c, 10 ** 6), c))
        kept = [c for c in held if self.ranks.get(c, 10 ** 6) <= keep_rank]
        return kept + [c for c in new if self.ranks[c] <= keep_rank] + [c for c in held if c not in kept]

    def _tail_fits(self, w: dict[str, float], c: str) -> bool:
        """Room for one more tail in its group and, for a high-beta name, in the high-beta bucket (a group taken over
        its cap gives up growth in it)."""
        group = sum(x for d, x in w.items() if d != self.tsmc and d in self.U and self.U[d].theme_group == self.U[c].theme_group)
        hb = sum(x for d, x in w.items() if d in self.F and self._hb(d))
        return (group + self.tail <= self._group_cap() - GROUP_MARGIN + EPS
                and not (self._hb(c) and hb + self.tail > self.reg["high_beta_cap"] - GROUP_MARGIN + EPS))

    def _holds(self, c: str, w: float) -> bool:
        """A holding after the day's lots: the nearest whole lot of under half a lot is none (the slivers a scaled
        sale leaves are sold), and an off-list name that can trade is sold."""
        if w <= EPS or not self._stays(c):
            return False
        return c in self.frozen or w * self.nav >= 0.5 * self.px[c] * 1000

    def _respect_buckets(self, final: dict[str, float], roles: dict[str, str]) -> dict[str, float]:
        """A bucket over its cap after the day's moves gives up only the excess, from the growth of its worst-ranked
        names first (11/4 acceptance: 2376 stayed at 8.64% inside the band, the server group came to 19.51% against
        19.5%, every buy in it froze and the cash stayed at 4.24%); a new name cut under the sliver floor is not bought.
        Young holdings cannot be cut, so they can keep a bucket over its cap; then nothing in that bucket may grow (the
        gate's rule). New names stop at the holdings maximum."""
        def trim_growth(names: list[str], cap: float) -> None:
            excess = sum(final[c] for c in names) - cap
            for c in sorted(names, key=lambda c: (-self.ranks.get(c, 10 ** 6), c)):     # worst first
                if excess <= EPS:
                    break
                w0 = self.w0.get(c, 0.0)
                cut = min(excess, max(0.0, final[c] - w0))
                final[c] -= cut
                excess -= cut
                if w0 <= EPS < final[c] < self.S["structure"]["tail_weight"][0] - EPS:
                    excess -= final[c]
                    final[c] = 0.0

        hb = [c for c in final if c in self.F and self._hb(c)]
        if sum(final[c] for c in hb) > self.reg["high_beta_cap"] - GROUP_MARGIN + EPS:    # the ideal fills it exactly
            trim_growth(hb, self.reg["high_beta_cap"] - GROUP_MARGIN)
        groups: dict[str, list[str]] = {}
        for c in final:
            if c != self.tsmc and c in self.U:
                groups.setdefault(self.U[c].theme_group, []).append(c)
        for names in groups.values():
            if sum(final[c] for c in names) > self._group_cap() - GROUP_MARGIN + EPS:
                trim_growth(names, self._group_cap() - GROUP_MARGIN)
        count = sum(1 for c, w in final.items() if self._holds(c, w))
        new = sorted((c for c in final if c not in self.w0 and final[c] > EPS),
                     key=lambda c: (roles.get(c) == "defensive", -self.ranks.get(c, 10 ** 6), c))   # worst first
        for c in new:
            if count <= self.S["holdings_target"]["max"]:
                break
            final[c] = 0.0
            count -= 1
            self.notes.append(f"{c} not bought: holdings at the maximum")
        return final

    def _cash_floor(self, final: dict[str, float], compliance: set[str]) -> dict[str, float]:
        """The gate counts cash after fees and taxes: the floor adds them, so CASH_MARGIN is left for lot rounding
        (11/4: 8.22% after costs against an 8.3% floor)."""
        cb, R = self.S["cash_buffer"], self.ctx.rules
        gross = sum(abs(final.get(c, 0.0) - self.w0.get(c, 0.0)) for c in set(final) | set(self.w0))
        sells = sum(max(0.0, w0 - final.get(c, 0.0)) for c, w0 in self.w0.items())
        floor = (max(cb["floor_min"], cb["floor_trade_mult"] * gross) + CASH_MARGIN
                 + R["fee_rate"] * gross + R["sell_tax_rate"] * sells)
        cash_est = 1 - sum(final.values())
        if cash_est >= floor - EPS:
            return final
        ups = {c: final[c] - self.w0.get(c, 0.0) for c in final if final[c] > self.w0.get(c, 0.0) + EPS and c not in compliance}
        total = sum(ups.values())
        if total > 0:
            k = max(0.0, 1 - (floor - cash_est) / total)
            for c, u in ups.items():
                final[c] = self.w0.get(c, 0.0) + k * u
            self.notes.append(f"buys scaled by {k:.2f} to keep cash ≥ {floor:.1%}")
        return final

    # ---- lots and summary ------------------------------------------------------------------------
    def lots(self, final: dict[str, float], compliance: set[str]) -> dict[str, int]:
        add, trim_to = self.S["add_cap"], self.S["passive_trim_to"]
        out = {}
        for c in sorted(final):
            w = final[c]
            if c in self.frozen:                     # cannot trade today, even when the platform values it at 0
                out[c] = self.current[c]
                continue
            if w <= EPS:
                continue
            if c in self.current and abs(w - self.w0.get(c, -1)) < EPS:
                out[c] = self.current[c]
                continue
            if c in compliance:
                cap = trim_to.get(c, trim_to["default"])
            elif w > self.w0.get(c, 0.0) + EPS:
                cap = add.get(c, add["default"])
                if (self.F[c].vol20 or 0) > self.S["high_vol"]["vol20"]:
                    cap = min(cap, self.S["high_vol"]["cap"])
            else:
                cap = None
            if cap is not None:
                cap *= 1 - FEE_MARGIN          # fees lower the post-trade NAV, which lifts every weight a little
            k = lots_for_weight(w, self.px[c], self.nav, cap)
            if c not in compliance and w > self.w0.get(c, 0.0) + EPS:
                # an add never sells: a holding a hair under its cap less the fee margin floored one lot under what
                # it holds, and a young one failed the gate's E_MIN_HOLD (11/14 review #3); keeping its lots adds
                # nothing, and the gate's cap checks only names bought today
                k = max(k, self.current.get(c, 0) // 1000)
            if k > 0:
                out[c] = k * 1000
        return out

    def _fit_lots(self, shares: dict[str, int], final: dict[str, float], compliance: set[str]) -> dict[str, int]:
        """Whole lots miss each weight by up to half a lot, and one lot of a dear stock is a real slice of the book
        (3443: 0.75%): rounded, the cash can fall under the gate's floor or the turnover go over its cap although the
        weights fit (11/4 acceptance, the days after the rebuild: 1.38% against 1.5%, 15.23% against 15%, and the gate
        took the neighbouring regime, whose ranking swapped cores). Counted as the gate counts them, one lot at a time
        comes off the buy rounded up the most until both hold: never a compliance trade, never below today's holding,
        and a new name keeps its first lot."""
        ctx, cb, R = self.ctx, self.S["cash_buffer"], self.ctx.rules
        if ctx.is_day1 or last_days(ctx.trade_date, R, self.S):
            return shares
        cap = turnover_cap(self.S, self.key, ctx.trade_date, ctx.regime_changed, ctx.rebuild, False)
        cut: dict[str, int] = {}
        while True:
            orders = derive_orders(shares, self.current)
            sim = simulate(ctx.dp.account.cash, self.current, self.value, orders, R["fee_rate"], R["sell_tax_rate"])
            floor = max(cb["floor_min"], cb["floor_trade_mult"] * sim.gross_trade_ratio)
            turnover = sum(o.shares * self.value[o.ticker] for o in orders if o.ticker not in compliance) / self.nav
            if sim.cash_ratio_after >= floor + LOT_CASH_TOL and turnover <= cap + LOT_TURNOVER_TOL:
                break
            buys = [c for c, n in shares.items() if c not in compliance and c not in self.frozen
                    and n > self.current.get(c, 1000)]
            if not buys:
                break
            c = max(buys, key=lambda c: (shares[c] * self.px[c] / self.nav - final.get(c, 0.0), c))
            shares[c] -= 1000
            cut[c] = cut.get(c, 0) + 1
        if cut:
            self.notes.append("whole lots over the gate's cash floor or turnover cap: "
                              + ", ".join(f"{c} {k} lot{'s' if k > 1 else ''} fewer" for c, k in sorted(cut.items())))
        return shares

    def _band_keeps(self, over: float, target: float) -> bool:
        """The next day's no-trade band keeps a weight this far over its target."""
        band = self.S["no_trade_band"]
        return over < band["abs"] and over < band["rel"] * max(target, EPS)

    def _round_up_idle(self, shares: dict[str, int], final: dict[str, float], compliance: set[str]) -> dict[str, int]:
        """The lag mode on an ordinary day: lots to the nearest leave each buy up to half a lot short and the high-vol
        cores stop under 7% less the fee margin, so the cash stayed over the range (11/4 acceptance: 3.08% the days
        after the rebuild, 3443, a lot of 0.75%, short by 0.36 points). While the cash is over the range top, the buy
        short the most gets one lot more where the next day's no-trade band keeps it, inside its cap, its group and the
        high-beta bucket, with the cash staying in the range and over the gate's floor and the turnover under its cap."""
        ctx, S, cb, R = self.ctx, self.S, self.S["cash_buffer"], self.ctx.rules
        if not S["structure"].get("refill_cash") or ctx.is_day1 or ctx.rebuild or last_days(ctx.trade_date, R, S):
            return shares
        lo, top = self.reg["cash"]
        cap = turnover_cap(S, self.key, ctx.trade_date, ctx.regime_changed, ctx.rebuild, False)
        gcap, hbcap = self._group_cap() - GROUP_MARGIN, self.reg["high_beta_cap"] - GROUP_MARGIN

        def gate(sh: dict[str, int]):
            orders = derive_orders(sh, self.current)
            sim = simulate(ctx.dp.account.cash, self.current, self.value, orders, R["fee_rate"], R["sell_tax_rate"])
            return sim, sum(o.shares * self.value[o.ticker] for o in orders if o.ticker not in compliance) / self.nav

        def short(c: str) -> float:
            return final[c] - shares.get(c, 0) * self.px[c] / self.nav

        def fits(c: str, after: dict[str, float]) -> bool:
            lot, w = self.px[c] * 1000 / self.nav, (shares.get(c, 0) + 1000) * self.px[c] / self.nav
            hi = S["add_cap"].get(c, S["add_cap"]["default"])
            if (self.F[c].vol20 or 0) > S["high_vol"]["vol20"]:
                hi = min(hi, S["high_vol"]["cap"])
            if w > hi * (1 - FEE_MARGIN) + EPS or not self._band_keeps(w - final[c], final[c]):
                return False
            if c != self.tsmc and c in self.U:
                g = self.U[c].theme_group
                if sum(x for d, x in after.items() if d != self.tsmc and d in self.U and self.U[d].theme_group == g) \
                        + lot > gcap + EPS:
                    return False
            return not self._hb(c) or sum(x for d, x in after.items() if d in self.F and self._hb(d)) + lot <= hbcap + EPS

        up: list[str] = []
        while True:
            sim, _ = gate(shares)
            if sim.cash_ratio_after <= top + EPS:
                break
            for c in sorted((c for c in final if c not in compliance and c not in self.frozen and c in self.F
                             and short(c) > EPS), key=lambda c: (-short(c), c)):
                if not fits(c, sim.weights_after):
                    continue
                trial = shares | {c: shares.get(c, 0) + 1000}
                s2, turnover = gate(trial)
                floor = max(lo, cb["floor_min"], cb["floor_trade_mult"] * s2.gross_trade_ratio)
                if s2.cash_ratio_after >= floor + LOT_CASH_TOL and turnover <= cap + LOT_TURNOVER_TOL:
                    shares = trial
                    up.append(c)
                    break
            else:
                break
        if up:
            self.notes.append(f"cash over the {top:.0%} range top after whole lots: "
                              + ", ".join(f"{c} {k} lot{'s' if k > 1 else ''}" for c, k in
                                          sorted((c, up.count(c)) for c in set(up))) + " rounded up")
        return shares


def build_baseline(ctx: BaselineContext, regime: str) -> Baseline:
    b = _Builder(ctx, regime)
    ideal, roles = b.ideal()
    final, compliance = b.trade(ideal, roles)
    shares = b._round_up_idle(b._fit_lots(b.lots(final, compliance), final, compliance), final, compliance)
    for c in shares:
        roles.setdefault(c, "tail")
    sim = simulate(ctx.dp.account.cash, b.current, b.value, derive_orders(shares, b.current), ctx.rules["fee_rate"],
                   ctx.rules["sell_tax_rate"])
    w = sim.weights_after
    beta = sum(x * (f.beta if (f := ctx.features.get(c)) is not None and f.beta is not None else 1.0)
               for c, x in w.items())
    return Baseline(
        regime=regime, target_shares=shares, weights=w, roles={c: roles[c] for c in shares}, ranks=b.ranks,
        est_cash_ratio=sim.cash_ratio_after, beta=beta,
        high_beta_weight=sum(x for c, x in w.items() if c != b.tsmc and c in b.F and b._hb(c)),
        defensive_weight=sum(x for c, x in w.items() if roles.get(c) == "defensive"),
        ai_weight=sum(x for c, x in w.items() if c in ctx.universe and ctx.universe[c].is_ai),
        compliance=frozenset(compliance), notes=tuple(b.notes))


def last_days(trade_date: date, rules: dict, strategy: dict) -> bool:
    """The contest's last trading days (strategy last_days_no_rebalance): compliance trades only, in every version
    (design §6.4)."""
    n = strategy["last_days_no_rebalance"]
    days = [date.fromisoformat(str(d)) for d in rules["trading_days"]]
    if n <= 0 or trade_date not in days[-n:]:
        return False
    # the lag mode still trades on those days but the final one (11/3 offense §3.5): a final-day trade earns half a
    # day of VWAP-to-close and pays the whole cost
    return not (strategy.get("last_days_open") and trade_date != days[-1])


def turnover_cap(S: dict, regime: str, trade_date: date, regime_changed: bool, rebuild: bool, frozen: bool) -> float:
    """The day's cap on non-compliance turnover (bought plus sold ÷ NAV), one rule for the baseline, the gate and the
    LLM merge: frozen days 0, the lag mode's one-time rebuild (no fixed cap unless one is configured: the day trades
    exactly the move to the ideal), a regime change, an event day, else the regime's."""
    if frozen:
        return 0.0
    if rebuild:
        cap = S["rank_rule"]["lag"]["rebuild"]["turnover"]
        return math.inf if cap is None else cap
    if regime_changed:
        return S["regime_change_turnover"]
    if trade_date in {date.fromisoformat(str(d)) for d in S["event_days"]}:
        return S["event_day_turnover"]
    return S["regimes"][regime]["turnover"]


def lots_for_weights(ctx: BaselineContext, weights: dict[str, float]) -> dict[str, int]:
    """Whole lots for given NAV weights under the same caps as a baseline (used after the day-1 rescale)."""
    return _Builder(ctx, "neutral").lots(weights, set())


def build_baselines(ctx: BaselineContext) -> dict[str, Baseline]:
    return {r: build_baseline(ctx, r) for r in REGIMES}
