"""Inputs to the D-Plan builder. `key` fields are temporary ids; the builder renumbers them to S/O/I/D."""
from dataclasses import dataclass
from datetime import datetime

from agent.ingest.datapack import DataPack


@dataclass(frozen=True)
class SourceRef:
    key: str
    authority: str
    url: str
    content_as_of: datetime
    name: str | None = None
    fetched_at: datetime | None = None


@dataclass(frozen=True)
class Fact:
    key: str
    source_keys: tuple[str, ...]
    statement: str
    values: dict[str, float]
    topic: str | None = None


@dataclass(frozen=True)
class InferenceSpec:
    key: str
    fact_keys: tuple[str, ...]
    logic: str
    counter_evidence: str | None
    conclusion: str | None = None
    confidence: float | None = None


@dataclass(frozen=True)
class MarketViewSpec:
    fact_keys: tuple[str, ...]
    logic: str
    regime: str
    stance: str
    counter_evidence: str | None
    confidence: float | None = None


@dataclass(frozen=True)
class TickerPlan:
    ticker: str
    target_shares: int
    inference_keys: tuple[str, ...]
    risk_check: str | None = None


@dataclass(frozen=True)
class RunMeta:
    model_provider: str
    model_version: str
    run_started_at: datetime
    code_version: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    tool_use_count: int | None = None


@dataclass(frozen=True)
class PlanInputs:
    dp: DataPack
    prev_close: dict[str, float]
    plans: dict[str, TickerPlan]
    facts: dict[str, Fact]
    sources: dict[str, SourceRef]
    inferences: dict[str, InferenceSpec]
    market_view: MarketViewSpec
    meta: RunMeta
    cash_band_halfwidth: float = 0.03


class PlanTooLarge(ValueError):
    """A D-Plan layer or reference list would exceed the schema's limits."""
