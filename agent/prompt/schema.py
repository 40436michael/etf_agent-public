"""The runtime JSON schema for Claude's decision (design §5.3), built for each run from today's allowed choices.

Only `enum`, `minItems`/`maxItems` and string lengths are used (no `multipleOf`, no `$ref`); the program re-checks
everything in `agent.llm.decision.parse_decision` whatever the model returns.
"""
MAX_INFERENCES = 12
MAX_OVERRIDES = 12
WEIGHT_BP = list(range(0, 2501, 50))
INFERENCE_IDS = [f"i{k}" for k in range(1, MAX_INFERENCES + 1)]
MOTIVES = ["none", "signal", "funding", "both"]
RESPONSES = ["follow_baseline", "override", "keep"]
CONFIDENCE = ["low", "mid", "high"]
LIMITS = {"market_logic": (20, 300), "market_counter": 150, "inference_logic": (20, 160), "inference_counter": 160,
          "facts": (1, 10), "inference_ids": (1, 8)}


def cash_bp_choices(cash_range: tuple[float, float]) -> list[int]:
    lo, hi = round(cash_range[0] * 10000), round(cash_range[1] * 10000)
    choices = [x for x in range(0, 2501, 50) if lo <= x <= hi]
    return choices or [int(round((lo + hi) / 2 / 50)) * 50]


def _text(lo: int, hi: int) -> dict:
    return {"type": "string", "minLength": lo, "maxLength": hi}


def _nullable(hi: int) -> dict:
    return {"anyOf": [{"type": "string", "maxLength": hi}, {"type": "null"}]}


def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def decision_schema(mode: str, allowed_regimes: list[str], cash_range: tuple[float, float],
                    market_fact_keys: list[str], fact_keys: list[str], tickers: list[str],
                    flag_tickers: list[str]) -> dict:
    lo_f, hi_f = LIMITS["facts"]
    lo_i, hi_i = LIMITS["inference_ids"]
    flag_ticker = {"type": "string", "enum": sorted(flag_tickers)} if flag_tickers else {"type": "string"}
    return _obj({
        "mode": {"type": "string", "enum": [mode]},
        "market_view": _obj({
            "regime": {"type": "string", "enum": list(allowed_regimes)},
            "target_cash_bp": {"type": "integer", "enum": cash_bp_choices(cash_range)},
            "basis_facts": {"type": "array", "items": {"type": "string", "enum": sorted(market_fact_keys)},
                            "minItems": lo_f, "maxItems": hi_f},
            "logic": _text(*LIMITS["market_logic"]),
            "counter_evidence": _nullable(LIMITS["market_counter"]),
            "confidence": {"type": "string", "enum": CONFIDENCE},
        }),
        "inferences": {"type": "array", "maxItems": MAX_INFERENCES, "items": _obj({
            "id": {"type": "string", "enum": INFERENCE_IDS},
            "facts": {"type": "array", "items": {"type": "string", "enum": sorted(fact_keys)},
                      "minItems": lo_f, "maxItems": hi_f},
            "logic": _text(*LIMITS["inference_logic"]),
            "counter_evidence": _nullable(LIMITS["inference_counter"]),
        })},
        "overrides": {"type": "array", "maxItems": MAX_OVERRIDES, "items": _obj({
            "ticker": {"type": "string", "enum": sorted(tickers)},
            "target_weight_bp": {"type": "integer", "enum": WEIGHT_BP},
            "inference_ids": {"type": "array", "items": {"type": "string", "enum": INFERENCE_IDS},
                              "minItems": lo_i, "maxItems": hi_i},
            "sell_motive": {"type": "string", "enum": MOTIVES},
        })},
        "flag_responses": {"type": "array", "maxItems": max(len(flag_tickers), 0), "items": _obj({
            "ticker": flag_ticker,
            "response": {"type": "string", "enum": RESPONSES},
            "inference_ids": {"type": "array", "items": {"type": "string", "enum": INFERENCE_IDS}, "maxItems": hi_i},
        })},
    })
