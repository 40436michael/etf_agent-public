from agent.dplan.merge import claude_book, merge_decision
from agent.features.baselines import build_baseline
from agent.llm.decision import Decision, FlagResponse, Override
from agent.risk.gate import run_gate
from tests.baseline_helpers import held_pack, make_ctx
from tests.test_baselines import holding_weights
from tests.test_logic_bugs_2 import current_weights, decision, gate_ctx

W0 = holding_weights()
CTX = make_ctx(held_pack(W0, 0.11), day1=False, holding_days=dict.fromkeys(W0, 10))
ANCHOR = build_baseline(CTX, "neutral").weights
SCALE = 1.0          # target_cash left as None keeps the book's own cash, so nothing is rescaled


def merge(anchor=ANCHOR, overrides=None, compliance=frozenset(), current=W0, target_cash=None, turnover=0.12):
    overrides = overrides or {}
    book = dict(anchor) | overrides
    cash = 1 - sum(book.values()) if target_cash is None else target_cash
    d = Decision("prelim", "neutral", cash, ("mkt.tw",), "測試用的市場判斷，至少二十個字的內容。", None, "mid", (),
                 tuple(Override(t, w, ("i1",), "none") for t, w in overrides.items()), ())
    return merge_decision(CTX, anchor, frozenset(compliance), d, current, turnover)


def test_override_replaces_the_anchor_weight():
    m = merge(overrides={"3002": 0.03})
    assert abs(m.intended["3002"] - 0.03 * SCALE) < 1e-9 and m.target_shares["3002"] > 0


def test_zero_override_sells_everything():
    assert merge(overrides={"3011": 0.0}, turnover=1.0).target_shares.get("3011", 0) == 0


def test_cap_is_clipped_and_recorded():
    m = merge(overrides={"3001": 0.12})
    assert m.final_weights["3001"] <= 0.09 * (1 - 0.003) + 1e-9 and any("3001" in f for f in m.fixes)


def test_tiny_override_is_not_executed():
    m = merge(overrides={"3001": W0["3001"] + 0.004})
    assert m.final_weights["3001"] == W0["3001"] and "3001" in m.not_executed


def test_turnover_scaled_but_compliance_kept():
    anchor = ANCHOR | {"3004": 0.09}                                           # 3004 由 10.6% 被動超限減到 9%
    current = W0 | {"3004": 0.106}
    m = merge(anchor=anchor, overrides={c: 0.0 for c in ("3009", "3010", "3011")} | {"3012": 0.05, "3013": 0.05},
              compliance={"3004"}, current=current)
    moved = sum(abs(m.final_weights.get(c, 0) - current.get(c, 0))
                for c in set(m.final_weights) | set(current) if c != "3004")
    assert moved <= 0.12 + 0.002 and abs(m.final_weights["3004"] - 0.09) < 0.001 and any("turnover" in f for f in m.fixes)


def test_target_cash_scales_the_book():
    m = merge(target_cash=0.05)
    assert abs(sum(m.intended.values()) - 0.95) < 1e-6


def test_a_small_move_the_anchor_itself_makes_is_kept():
    """The baseline cut a move short at its turnover cap; the merge must not band it away a second time (11/2: the
    lag mode's bigger rebuild left many such moves and the LLM version failed E_MECHANICAL with no override at all)."""
    c = "2801"                                                   # the anchor holds it (lot rounding aside)
    anchor = dict(ANCHOR) | {c: W0[c] + 0.006}                  # below the 1.5-point band
    m = merge(anchor=anchor, turnover=1.0)
    assert abs(m.final_weights[c] - (W0[c] + 0.006)) < 1e-9
    assert abs(m.final_weights["3001"] - ANCHOR["3001"]) < 1e-9          # the anchor's +1.2 points, under the band too
    assert m.mechanical_l1 < 0.002                               # only lot-rounding slivers are banded


def test_cash_rescaling_noise_on_a_name_the_anchor_holds_still_is_banded():
    held_still = [x for x in sorted(W0) if abs(ANCHOR.get(x, 0) - W0[x]) < 0.001]
    m = merge(target_cash=1 - sum(ANCHOR.values()) - 0.01, turnover=1.0)        # one point less cash: all grow a bit
    assert len(held_still) > 10 and all(m.final_weights[x] == W0[x] for x in held_still)


def test_keep_holds_the_current_shares_when_the_anchor_sells():
    """A holding flag answered keep means today's shares (system prompt); the merge used to read only the overrides,
    so the D-Plan sold a name whose cited inference said hold (audit 2026-11, E3)."""
    c = "3011"
    anchor = {k: w for k, w in ANCHOR.items() if k != c}                 # the anchor sells 3011
    d = Decision("prelim", "neutral", 1 - sum(anchor.values()) - W0[c], ("mkt.tw",),
                 "測試用的市場判斷，至少二十個字的內容。", None, "mid", (), (), (FlagResponse(c, "keep", ("i1",)),))
    m = merge_decision(CTX, anchor, frozenset(), d, W0, 0.12)
    assert m.target_shares[c] == CTX.dp.tradable_shares[c]
    assert claude_book(anchor, d, W0)[c] == W0[c]                       # the tilt budget counts the keep


def test_keep_on_a_name_the_anchor_leaves_alone_changes_nothing():
    c = "3008"                                                          # the anchor holds it at today's 5%
    assert abs(ANCHOR[c] - W0[c]) < 1e-3
    d = Decision("prelim", "neutral", 1 - sum(ANCHOR.values()), ("mkt.tw",), "測試用的市場判斷，至少二十個字的內容。",
                 None, "mid", (), (), (FlagResponse(c, "keep", ("i1",)),))
    assert merge_decision(CTX, ANCHOR, frozenset(), d, W0, 0.12).target_shares == merge().target_shares


# 11/10: the anchor held 8.5% cash after its turnover cap, Claude's target cash had to be in the 1.5–3% range, and the
# scaling took the anchor's moves in the server group from its 19.49% to 20.2–20.6% (E_THEME_GROUP); with no room
# left, Claude sold 2395, a tail held under 5 days (E_MIN_HOLD). All six attempts failed, prelim and morning.
BOOK = {"2330": 0.20, "3014": 0.09, "3023": 0.07, "3032": 0.03} | dict.fromkeys(("3001", "3002", "3003", "3004"), 0.06)
BOOK |= dict.fromkeys(("3006", "3007", "3008"), 0.05) | {"2801": 0.03, "2802": 0.03, "2803": 0.02}
BOOK |= {f"{3015 + i}": 0.01 for i in range(4)}
SERVER = ("3014", "3023", "3032")                     # 伺服器 ODM in the synthetic universe


def scaled_to_3pct(book, moves, overrides=None, holding_days=None):
    """The anchor makes `moves` and holds the rest at today's weights; Claude asks for 3% cash."""
    ctx = make_ctx(held_pack(book, 1 - sum(book.values())), day1=False,
                   holding_days=dict.fromkeys(book, 10) | (holding_days or {}))
    cur = current_weights(ctx)
    anchor = cur | moves
    m = merge_decision(ctx, anchor, frozenset(), decision(0.03, overrides or {}), cur, 0.12)
    return ctx, cur, anchor, m, run_gate(gate_ctx(ctx, frozenset()), m.target_shares)


def total(w, names):
    return sum(w.get(c, 0.0) for c in names)


def test_the_target_cash_scaling_does_not_take_a_group_over_its_cap():
    _, _, anchor, m, errs = scaled_to_3pct(BOOK, {"3014": 0.075, "3032": 0.049})   # 3014 sold, 3032 bought
    assert total(anchor, SERVER) <= 0.195 and total(m.intended, SERVER) > 0.20
    assert not [e for e in errs if e.code == "E_THEME_GROUP"]
    assert total(m.final_weights, SERVER) <= 0.195 + 1e-9
    assert all(m.final_weights[c] >= anchor[c] - 1e-9 for c in ("3014", "3032"))     # the anchor's own moves stay


def test_a_sale_the_band_swallows_still_leaves_the_group_under_its_cap():
    _, cur, _, m, errs = scaled_to_3pct(BOOK, {"3014": 0.075, "3032": 0.049}, overrides={"3014": 0.08})
    assert "3014" in m.not_executed and m.final_weights["3014"] == cur["3014"]     # 0.4 points: back to today's
    assert not [e for e in errs if e.code == "E_THEME_GROUP"]


def test_the_target_cash_scaling_does_not_take_the_high_beta_bucket_over_its_cap():
    book = {"2330": 0.20, "3003": 0.09, "3006": 0.09, "3009": 0.09, "3012": 0.06}       # every third name: beta 1.7
    book |= dict.fromkeys(("3001", "3002", "3004", "3007", "3008"), 0.05) | {"2801": 0.03, "2802": 0.03, "2803": 0.02}
    high = ("3003", "3006", "3009", "3012")
    _, _, anchor, m, errs = scaled_to_3pct(book, {"3012": 0.074})
    assert total(anchor, high) <= 0.345 and total(m.intended, high) > 0.35
    assert not [e for e in errs if e.code == "E_HIGH_BETA"] and total(m.final_weights, high) <= 0.345 + 1e-9


def test_an_override_selling_a_holding_under_its_minimum_hold_keeps_it():
    ctx, _, _, m, errs = scaled_to_3pct(BOOK, {}, overrides={"3016": 0.0}, holding_days={"3016": 2})
    assert m.target_shares["3016"] == ctx.dp.tradable_shares["3016"] and any("3016" in f for f in m.fixes)
    assert not [e for e in errs if e.code == "E_MIN_HOLD"]


def test_a_group_over_its_margin_with_nothing_to_cut_adds_no_fix():
    """The fixes open the retry hint Claude reads (E_MECHANICAL); a group already over the lot margin with no growth
    in it is not a fix."""
    book = BOOK | {"3014": 0.10}                                       # the server group at 20% today
    ctx = make_ctx(held_pack(book, 1 - sum(book.values())), day1=False, holding_days=dict.fromkeys(book, 10))
    cur = current_weights(ctx)
    m = merge_decision(ctx, cur, frozenset(), decision(1 - sum(cur.values()), {}), cur, 0.12)
    assert total(cur, SERVER) > 0.195 and not any("伺服器 ODM" in f for f in m.fixes)
