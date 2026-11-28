"""The LLM version (design §4.1, §5.3–§5.5): prompt → claude → decision → merge → gate, resuming the same session
with the gate's errors at most `max_resumes` times. Anything that goes wrong leaves the program version standing.

Everything this stage reads and writes is kept under `<run_dir>/llm/`.
"""
import json
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace

from agent.config import REPO_ROOT, load_llm
from agent.day import DayContext, VersionResult, assemble_version, gate_context, stock_fact_for
from agent.dplan.merge import anchor_turnover, claude_book, merge_decision
from agent.dplan.model import InferenceSpec, MarketViewSpec, RunMeta
from agent.dplan.templates import CONFIDENCE
from agent.features.baselines import turnover_cap
from agent.features.day1 import rescale_to_invest
from agent.llm.claude_runner import classify_error, retryable, run_structured
from agent.llm.decision import Decision, parse_decision
from agent.prompt.build import build_packet, build_system_prompt, packet_extras, prompt_hashes, resume_message
from agent.prompt.schema import decision_schema
from agent.risk.gate import run_gate
from agent.risk.llm_checks import budget_for, check_cash_target, check_flags, check_mechanical, check_tilt, number_warnings
from agent.timeutil import now_tpe
from agent.version import code_version

ORDER = ("risk_off", "neutral", "risk_on")
NO_OUTPUT = "上一次沒有收到符合 schema 的 JSON，請依同一個 schema 重新回覆完整的決策。"


@dataclass(frozen=True)
class LlmOutcome:
    status: str                       # ok, failed, skipped
    version: VersionResult | None
    calls: int
    tokens_in: int
    tokens_out: int
    model: str | None
    error_kind: str | None
    gate_log: list
    warnings: list[str]
    decision: Decision | None


def _dump(path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _rule_numbers(obj, out: set[float] | None = None) -> set[float]:
    """Every number in the yaml files, as written and as a percentage: the rules table quotes them."""
    out = set() if out is None else out
    if isinstance(obj, dict):
        for v in obj.values():
            _rule_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _rule_numbers(v, out)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out |= {abs(float(obj)), abs(float(obj)) * 100}
    return out


class _Tally:
    def __init__(self):
        self.calls = self.tokens_in = self.tokens_out = 0
        self.model: str | None = None
        self.gate_log: list = []

    def outcome(self, status: str, kind: str | None, version=None, warnings=None, decision=None) -> LlmOutcome:
        return LlmOutcome(status, version, self.calls, self.tokens_in, self.tokens_out, self.model, kind,
                          self.gate_log, warnings or [], decision)


def run_llm_version(day: DayContext, program: VersionResult | None, *, budget_key: str = "prelim",
                    anchor_weights: dict[str, float] | None = None, allowed_extra: tuple[str, ...] = (),
                    previous: str | None = None, memory: str = "", triggers: tuple[str, ...] = (),
                    runner: Callable = run_structured) -> LlmOutcome:
    """`program` is the version already sent this round (None in the morning, when last night's stands)."""
    tally = _Tally()
    llm_dir = day.run_dir / "llm"
    llm_dir.mkdir(parents=True, exist_ok=True)
    try:
        return _run(day, program, tally, llm_dir, budget_key, anchor_weights, allowed_extra, previous, memory,
                    triggers, runner)
    except Exception as e:                   # the program version has already been sent; never let this escape
        (llm_dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        return tally.outcome("failed", f"exception:{type(e).__name__}")


def _run(day: DayContext, program: VersionResult | None, tally: _Tally, llm_dir, budget_key: str,
         anchor_weights: dict[str, float] | None, allowed_extra: tuple[str, ...], previous: str | None, memory: str,
         triggers: tuple[str, ...], runner: Callable) -> LlmOutcome:
    S, R, U, dp = day.strategy, day.rules, day.universe, day.dp
    cfg = load_llm()
    started = now_tpe()
    day1 = dp.is_day1
    i = ORDER.index(day.regime.suggested)
    allowed = tuple(dict.fromkeys([day.regime.suggested] + [ORDER[j] for j in (i - 1, i + 1) if 0 <= j < len(ORDER)]
                                  + list(allowed_extra)))
    day1_band = (1 - day.day1[2], 1 - day.day1[1])
    if day1:
        cash_range = day1_band
    else:
        cash_range = (min(S["regimes"][r]["cash"][0] for r in allowed), max(S["regimes"][r]["cash"][1] for r in allowed))

    def anchor_for(regime: str) -> dict[str, float]:
        if anchor_weights is not None:
            return dict(anchor_weights)
        w = day.baselines[regime].weights
        return rescale_to_invest(w, day.day1[0]) if day1 else dict(w)

    budget_mid = budget_for(S, budget_key, day1, "mid")
    label = {"prelim": "所選盤勢的基準組合" + ("（已縮成投入比例 f）" if day1 else ""),
             "morning_same": "前一晚的最終組合", "morning_change": "新盤勢的基準組合"}[budget_key]
    extras = packet_extras(day, mode=day.mode, anchor_label=label, allowed_regimes=allowed, cash_range=cash_range,
                           budget=asdict(budget_mid), previous=previous, memory=memory, triggers=triggers)
    current = dp.tradable_shares
    price = dp.prices_from_pack | day.prev_close
    nav = dp.account.nav_tradable
    current_w = {c: n * price.get(c, 0.0) / nav for c, n in current.items()}
    reg = day.regime.suggested
    if not day1 and day.rank is not None and day.rank.mode == "lag":     # 11/11 design §3.3
        cap = turnover_cap(S, reg, day.trade_date, day.changed, day.ctx.rebuild, False)
        try:
            extras = replace(extras, turnover=anchor_turnover(day.ctx, anchor_for(reg), day.baselines[reg].compliance,
                                                              current_w, cap, cash_range, reg, day.mode))
        except Exception:                    # advice for Claude only: the packet goes without the line
            (llm_dir / "turnover_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
    tickers = sorted((set(dp.tradable_shares) | set(extras.shortlist.all)
                      | set().union(*(anchor_for(r) for r in allowed))) & set(U))
    stock_keys = [f"stk.{c}" for c in tickers if stock_fact_for(day, c).source_keys]
    market_keys = sorted(day.facts)
    flag_tickers = sorted({f.ticker for f in extras.flags})
    system = build_system_prompt(R, S)
    packet = build_packet(day, extras)
    schema = decision_schema(day.mode, list(allowed), cash_range, market_keys, market_keys + stock_keys, tickers,
                             flag_tickers)
    (llm_dir / "prompt").mkdir(exist_ok=True)
    (llm_dir / "prompt" / "system.md").write_text(system, encoding="utf-8")
    (llm_dir / "prompt" / "packet.md").write_text(packet, encoding="utf-8")
    _dump(llm_dir / "prompt" / "hashes.json", prompt_hashes(system, packet))
    _dump(llm_dir / "schema.json", schema)

    session, message = None, packet
    timeout = cfg["timeouts"].get(day.mode, cfg["timeouts"]["prelim"])
    for attempt in range(1, cfg["max_resumes"] + 2):
        res = runner(message, system, schema, run_dir=llm_dir / f"attempt{attempt}", resume_session=session,
                     timeout_s=timeout)
        tally.calls += 1
        tally.tokens_in += (res.input_tokens or 0) + (res.cache_tokens or 0)
        tally.tokens_out += res.output_tokens or 0
        tally.model = res.model or tally.model
        session = res.session_id or session
        if not res.ok:
            kind = classify_error(res)
            tally.gate_log.append([{"code": "E_OUTPUT", "path": "claude", "value": kind}])
            if not retryable(kind) or session is None:
                return tally.outcome("failed", kind)
            message = NO_OUTPUT
            continue
        _dump(llm_dir / f"decision{attempt}.json", res.structured)
        d, errs = parse_decision(res.structured, fact_keys=set(market_keys + stock_keys), tickers=set(tickers),
                                 flag_tickers=set(flag_tickers), allowed_regimes=allowed, cash_range=cash_range)
        if d is not None:
            anchor = anchor_for(d.regime)
            base = day.baselines[d.regime]
            cap = None if day1 else turnover_cap(S, d.regime, day.trade_date, day.changed, day.ctx.rebuild, False)
            m = merge_decision(day.ctx, anchor, base.compliance, d, current_w, cap)
            _dump(llm_dir / f"merge{attempt}.json", {"fixes": m.fixes, "not_executed": m.not_executed,
                                                    "mechanical_l1": m.mechanical_l1, "final_weights": m.final_weights})
            book = claude_book(anchor, d, current_w)
            moved = {c: current_w[c] for c, n in current.items()
                     if m.target_shares.get(c, 0) != n and c not in base.compliance}
            errs = (run_gate(gate_context(day, d.regime, day1_band if day1 else None, base.compliance), m.target_shares)
                    + check_tilt(anchor, book, budget_for(S, budget_key, day1, d.confidence), set(extras.shortlist.all),
                                 S["tsmc_code"])
                    + check_flags(list(extras.flags), d, moved)
                    + check_cash_target(d, day1_band if day1 else tuple(S["regimes"][d.regime]["cash"]))
                    + check_mechanical(m))
        tally.gate_log.append([asdict(e) for e in errs])
        _dump(llm_dir / f"gate{attempt}.json", [asdict(e) for e in errs])
        if errs:
            message = resume_message(errs)
            continue
        version = _assemble(day, d, base, m, tally, started, llm_dir, cfg)
        texts = [(d.logic + (d.counter_evidence or ""), d.basis_facts)] + \
                [(x.logic + (x.counter_evidence or ""), x.fact_keys) for x in d.inferences]
        facts = dict(day.facts) | {k: stock_fact_for(day, k[4:]) for k in stock_keys}
        warnings = number_warnings(texts, facts, _rule_numbers(S) | _rule_numbers(R))
        _dump(llm_dir / "warnings.json", warnings)
        if version.status != "ok":
            return tally.outcome("failed", "self_check", version, warnings, d)
        return tally.outcome("ok", None, version, warnings, d)
    return tally.outcome("failed", "gate")


def _assemble(day: DayContext, d: Decision, base, m, tally: _Tally, started, llm_dir, cfg: dict) -> VersionResult:
    inferences = {f"llm.{x.id}": InferenceSpec(f"llm.{x.id}", x.fact_keys, x.logic, x.counter_evidence)
                  for x in d.inferences}
    reason_cap = day.rules["schema_caps"]["reason_refs"]       # a no-trade row allows fewer references than a decision
    ticker_inf = {o.ticker: tuple(f"llm.{k}" for k in o.inference_ids)[:reason_cap] for o in d.overrides}
    for fr in d.flag_responses:
        if fr.inference_ids and fr.ticker not in ticker_inf:
            ticker_inf[fr.ticker] = tuple(f"llm.{k}" for k in fr.inference_ids)[:reason_cap]
    market_view = MarketViewSpec(d.basis_facts, d.logic, d.regime, day.strategy["regimes"][d.regime]["stance"],
                                 d.counter_evidence,
                                 CONFIDENCE[d.confidence])
    meta = RunMeta("anthropic", tally.model or cfg["model"], started, code_version(REPO_ROOT, llm_dir / "code.diff"),
                   tally.tokens_in, tally.tokens_out)
    return assemble_version(day, d.regime, base, m.target_shares, market_view, meta, llm_dir, version="llm",
                            extra_inferences=inferences, ticker_inferences=ticker_inf)
