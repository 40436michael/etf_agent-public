"""Claude's decision as typed values, checked strictly against today's limits whatever the model returned."""
from dataclasses import dataclass

from agent.prompt.schema import CONFIDENCE, INFERENCE_IDS, LIMITS, MOTIVES, RESPONSES
from agent.risk.gate import GateError


@dataclass(frozen=True)
class LlmInference:
    id: str
    fact_keys: tuple[str, ...]
    logic: str
    counter_evidence: str | None


@dataclass(frozen=True)
class Override:
    ticker: str
    target_weight: float
    inference_ids: tuple[str, ...]
    sell_motive: str


@dataclass(frozen=True)
class FlagResponse:
    ticker: str
    response: str
    inference_ids: tuple[str, ...]


@dataclass(frozen=True)
class Decision:
    mode: str
    regime: str
    target_cash: float
    basis_facts: tuple[str, ...]
    logic: str
    counter_evidence: str | None
    confidence: str
    inferences: tuple[LlmInference, ...]
    overrides: tuple[Override, ...]
    flag_responses: tuple[FlagResponse, ...]


def _text_ok(s, lo: int, hi: int) -> bool:
    return isinstance(s, str) and lo <= len(s.strip()) <= hi


def _counter_ok(s, hi: int) -> bool:
    return s is None or (isinstance(s, str) and len(s) <= hi)


def parse_decision(raw: dict, *, fact_keys: set[str], tickers: set[str], flag_tickers: set[str],
                   allowed_regimes: tuple[str, ...], cash_range: tuple[float, float]) -> tuple[Decision | None, list[GateError]]:
    errs: list[GateError] = []

    def bad(code: str, path: str, value, expected: str, hint: str) -> None:
        errs.append(GateError(code, path, value, expected, hint))

    try:
        mv, infs, ovs, frs = raw["market_view"], raw["inferences"], raw["overrides"], raw["flag_responses"]
        regime, cash_bp = mv["regime"], mv["target_cash_bp"]
    except (KeyError, TypeError) as e:
        return None, [GateError("E_SCHEMA", "decision", repr(e), "schema 的所有欄位", "依 schema 重新回覆完整的 JSON")]
    if regime not in allowed_regimes:
        bad("E_REGIME_JUMP", "market_view/regime", regime, "、".join(allowed_regimes), "盤勢只能是程式建議或相鄰一級")
    lo, hi = round(cash_range[0] * 10000), round(cash_range[1] * 10000)
    if not isinstance(cash_bp, int) or cash_bp % 50 or not lo - 50 < cash_bp < hi + 50:
        bad("E_CASH_BAND", "market_view/target_cash_bp", cash_bp, f"{lo}–{hi} 之間、50 的倍數", "目標現金放在範圍內")
    if not 1 <= len(mv.get("basis_facts") or []) <= 10:
        bad("E_SCHEMA", "market_view/basis_facts", len(mv.get("basis_facts") or []), "1–10 個", "引用 1–10 個市場事實")
    for k in mv.get("basis_facts") or []:
        if k not in fact_keys:
            bad("E_REF_FACT", "market_view/basis_facts", k, "資料包裡的事實代號", "只引用資料包第 4 段的代號")
    if not _text_ok(mv.get("logic"), *LIMITS["market_logic"]):
        bad("E_SCHEMA", "market_view/logic", len(str(mv.get("logic") or "")), "20–300 字", "市場判斷寫 20–300 字")
    if not _counter_ok(mv.get("counter_evidence"), LIMITS["market_counter"]):
        bad("E_SCHEMA", "market_view/counter_evidence", "too long", "≤150 字或 null", "縮短反方證據")
    if mv.get("confidence") not in CONFIDENCE:
        bad("E_SCHEMA", "market_view/confidence", mv.get("confidence"), "low、mid、high", "填 low、mid 或 high")

    ids = [i.get("id") for i in infs]
    if len(ids) != len(set(ids)) or any(x not in INFERENCE_IDS for x in ids):
        bad("E_SCHEMA", "inferences/id", ids, "i1–i12 且不重複", "推論代號依序用 i1、i2…")
    for n, i in enumerate(infs):
        facts = i.get("facts") or []
        if not 1 <= len(facts) <= 10:
            bad("E_SCHEMA", f"inferences/{n}/facts", len(facts), "1–10 個", "每筆推論引用 1–10 個事實")
        for k in facts:
            if k not in fact_keys:
                bad("E_REF_FACT", f"inferences/{n}/facts", k, "資料包裡的事實代號", "只引用資料包裡的代號")
        if not _text_ok(i.get("logic"), *LIMITS["inference_logic"]):
            bad("E_SCHEMA", f"inferences/{n}/logic", len(str(i.get("logic") or "")), "20–160 字", "推論寫 20–160 字")
        if not _counter_ok(i.get("counter_evidence"), LIMITS["inference_counter"]):
            bad("E_SCHEMA", f"inferences/{n}/counter_evidence", "too long", "≤160 字或 null", "縮短反方證據")
    known = set(ids)

    seen: set[str] = set()
    for n, o in enumerate(ovs):
        t, bp = o.get("ticker"), o.get("target_weight_bp")
        if t not in tickers:
            bad("E_TILT", f"overrides/{n}/ticker", t, "持股、錨裡的股票或短名單", "新增的股票只能從短名單挑")
        if t in seen:
            bad("E_SCHEMA", f"overrides/{n}/ticker", t, "每檔只列一次", "合併同一檔的 override")
        seen.add(t)
        if not isinstance(bp, int) or bp % 50 or not 0 <= bp <= 2500:
            bad("E_SCHEMA", f"overrides/{n}/target_weight_bp", bp, "0–2500、50 的倍數", "權重以 50bp 為單位")
        refs = o.get("inference_ids") or []
        if not 1 <= len(refs) <= 8 or any(r not in known for r in refs):
            bad("E_REF_FACT", f"overrides/{n}/inference_ids", refs, "1–8 個已寫出的推論代號", "引用 inferences 裡的代號")
        if o.get("sell_motive") not in MOTIVES:
            bad("E_SCHEMA", f"overrides/{n}/sell_motive", o.get("sell_motive"), "、".join(MOTIVES), "填 none、signal、funding 或 both")
    for n, f in enumerate(frs):
        if f.get("ticker") not in flag_tickers:
            bad("E_SCHEMA", f"flag_responses/{n}/ticker", f.get("ticker"), "有旗標的股票", "只回應第 7 段列出的旗標")
        if f.get("response") not in RESPONSES:
            bad("E_SCHEMA", f"flag_responses/{n}/response", f.get("response"), "、".join(RESPONSES), "填 follow_baseline、override 或 keep")
        if any(r not in known for r in f.get("inference_ids") or []):
            bad("E_REF_FACT", f"flag_responses/{n}/inference_ids", f.get("inference_ids"), "已寫出的推論代號", "引用 inferences 裡的代號")
    if errs:
        return None, errs
    return Decision(
        mode=str(raw.get("mode")), regime=regime, target_cash=cash_bp / 10000, basis_facts=tuple(mv["basis_facts"]),
        logic=mv["logic"].strip(), counter_evidence=mv.get("counter_evidence"), confidence=mv["confidence"],
        inferences=tuple(LlmInference(i["id"], tuple(i["facts"]), i["logic"].strip(), i.get("counter_evidence"))
                         for i in infs),
        overrides=tuple(Override(o["ticker"], o["target_weight_bp"] / 10000, tuple(o["inference_ids"]), o["sell_motive"])
                        for o in ovs),
        flag_responses=tuple(FlagResponse(f["ticker"], f["response"], tuple(f.get("inference_ids") or []))
                             for f in frs)), []
