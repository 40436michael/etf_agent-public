"""Test tools for the LLM version: a scripted claude runner and decisions that fit a prepared day."""
from datetime import date

import pytest

from agent.day import DayContext, prepare_day, program_version
from agent.features.day1 import rescale_to_invest
from agent.llm.claude_runner import ClaudeResult
from agent.prompt.build import packet_extras
from tests.world_helpers import NOW, fixture_fetchers, run_day1, write_day2_pack

LOGIC = "盤勢分數與市場事實都沒有明顯轉向，維持程式建議的盤勢與基準組合，不做額外調整。"
REASON = "依引用的市場事實，指數與成交都沒有明顯變化，這一筆依因子模型的排序調整權重。"


class FakeRunner:
    """Plays back prepared results in order and records what each call received."""

    def __init__(self, results: list):
        self.results = list(results)
        self.calls: list[dict] = []

    def __call__(self, user_input, system_prompt, schema, *, run_dir, cfg=None, timeout_s=None, resume_session=None):
        self.calls.append({"user_input": user_input, "resume_session": resume_session, "schema": schema})
        r = self.results.pop(0)
        return r(len(self.calls)) if callable(r) else r


def ok(decision: dict):
    return lambda n: ClaudeResult(True, decision, "claude-opus-5-5", f"s{n}", 1000, 200, None, 0, "", 500)


def err(kind: str):
    return lambda n: ClaudeResult(False, None, "claude-opus-5-5", f"s{n}", 10, 0, kind, 1, "", None)


def _anchor(day: DayContext, regime: str) -> dict[str, float]:
    w = day.baselines[regime].weights
    return rescale_to_invest(w, day.day1[0]) if day.dp.is_day1 else dict(w)


def _cash_bp(day: DayContext, regime: str) -> int:
    lo, hi = (1 - day.day1[2], 1 - day.day1[1]) if day.dp.is_day1 else tuple(day.strategy["regimes"][regime]["cash"])
    own = 1 - sum(_anchor(day, regime).values())
    choices = [x for x in range(0, 2501, 50) if lo * 10000 <= x <= hi * 10000]
    return min(choices, key=lambda x: (abs(x / 10000 - own), x))


def decision_for(day: DayContext, overrides: dict[str, int] | None = None, regime: str | None = None) -> dict:
    """A valid decision for `day`: the suggested regime, cash next to the anchor's own, every flag answered."""
    regime = regime or day.regime.suggested
    market = "mkt.tw" if "mkt.tw" in day.facts else "acct"
    flags = packet_extras(day, mode=day.mode, anchor_label="", allowed_regimes=(regime,), cash_range=(0.0, 0.25),
                          budget={"budget": 0, "per_name": 0, "tsmc_per_name": 0, "max_new": 0, "max_drop": 0}).flags
    return {
        "mode": day.mode,
        "market_view": {"regime": regime, "target_cash_bp": _cash_bp(day, regime), "basis_facts": [market],
                        "logic": LOGIC, "counter_evidence": None, "confidence": "mid"},
        "inferences": [{"id": "i1", "facts": [market], "logic": REASON, "counter_evidence": None}],
        "overrides": [{"ticker": t, "target_weight_bp": bp, "inference_ids": ["i1"], "sell_motive": "none"}
                      for t, bp in (overrides or {}).items()],
        "flag_responses": [{"ticker": t, "response": "follow_baseline", "inference_ids": []}
                           for t in sorted({f.ticker for f in flags})],
    }


def too_big(day: DayContext) -> dict[str, int]:
    """One override five points above the anchor's largest non-TSMC name: over the per-name tilt cap."""
    anchor = _anchor(day, day.regime.suggested)
    c = max((c for c in anchor if c != day.strategy["tsmc_code"]), key=lambda k: (anchor[k], k))
    return {c: int(round(anchor[c] * 10000 / 50)) * 50 + 500}


@pytest.fixture
def day2(tmp_path):
    paths, frame, taiex = run_day1(tmp_path, date(2026, 10, 27))
    write_day2_pack(tmp_path, paths, frame, {})
    day = prepare_day(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW)
    return day, program_version(day)
