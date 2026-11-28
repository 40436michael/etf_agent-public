"""Parse the platform's DataPack (DataPack 規格書 v4.3). Pure parsing, no network."""
import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from agent.timeutil import parse_iso


@dataclass(frozen=True)
class Holding:
    code: str
    shares: int
    receivable_shares: int
    close_price: float | None
    tradable_weight: float | None


@dataclass(frozen=True)
class Account:
    cash: float                       # usable cash, already excludes receivable dividends
    nav_tradable: float               # denominator for weights and the cash ratio
    aum: float                        # includes receivables; never used for ratios
    receivable_cash: float
    cash_ratio_tradable: float | None
    holdings_count: int               # counts shares > 0 only


@dataclass(frozen=True)
class DataPack:
    team_id: str
    trade_date: date
    as_of_date: date | None
    generated_at: datetime
    missing: tuple[str, ...]
    prev_outcome: str
    void_reasons: tuple[str, ...]
    excluded_codes: tuple[str, ...]
    account: Account | None
    holdings: tuple[Holding, ...] | None
    violations: int
    notices: int
    incidents: tuple[dict, ...]
    path: Path

    @property
    def settled(self) -> bool:
        return "prev_settlement" not in self.missing and self.account is not None

    @property
    def tradable_shares(self) -> dict[str, int]:
        return {h.code: h.shares for h in self.holdings or () if h.shares > 0}

    @property
    def receivable_only(self) -> tuple[str, ...]:
        return tuple(h.code for h in self.holdings or () if h.shares == 0 and h.receivable_shares > 0)

    @property
    def is_day1(self) -> bool:
        return self.settled and self.as_of_date is None and self.holdings == ()

    @property
    def prices_from_pack(self) -> dict[str, float]:
        return {h.code: h.close_price for h in self.holdings or () if h.close_price is not None}


class SettlementMissing(RuntimeError):
    """The previous day's settlement is not out yet; the pack must not be treated as empty."""


def _date(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def load_datapack(path: Path) -> DataPack:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    acct = d.get("account")
    account = None
    if acct is not None:
        account = Account(
            cash=float(acct["cash"]),
            nav_tradable=float(acct["nav_tradable"]),
            aum=float(acct["aum"]),
            receivable_cash=float(acct.get("receivable_cash") or 0.0),
            cash_ratio_tradable=acct.get("cash_ratio_tradable"),
            holdings_count=int(acct["holdings_count"]),
        )
    raw_holdings = d.get("holdings")
    holdings = None
    if raw_holdings is not None:
        holdings = tuple(
            Holding(
                code=h["code"],
                shares=int(h["shares"]),
                receivable_shares=int(h.get("receivable_shares") or 0),
                close_price=None if h.get("close_price") is None else float(h["close_price"]),
                tradable_weight=h.get("tradable_weight"),
            )
            for h in raw_holdings
        )
    prev = d.get("prev_day_orders") or {}
    comp = d.get("compliance") or {}
    return DataPack(
        team_id=d["team_id"],
        trade_date=date.fromisoformat(d["trade_date"]),
        as_of_date=_date(d.get("as_of_date")),
        generated_at=parse_iso(d["generated_at"]),
        missing=tuple(d.get("missing") or ()),
        prev_outcome=prev.get("outcome", "unknown"),
        void_reasons=tuple(prev.get("void_reasons") or ()),
        excluded_codes=tuple(prev.get("excluded_codes") or ()),
        account=account,
        holdings=holdings,
        violations=int(comp.get("violations") or 0),
        notices=int(comp.get("notices") or 0),
        incidents=tuple(comp.get("incidents") or ()),
        path=Path(path),
    )


def require_settled(dp: DataPack) -> None:
    if not dp.settled:
        raise SettlementMissing(f"{dp.path.name}: settlement for {dp.trade_date} is not out yet (missing={list(dp.missing)})")


def find_latest_datapack(inbox: Path, trade_date: date | None = None, after: date | None = None) -> Path | None:
    """Newest DataPack in the inbox, by its own generated_at; matched on content, not file name.
    `after` keeps only packs for a later trade date (the evening run must not pick up today's old pack)."""
    best: tuple[datetime, Path] | None = None
    for p in Path(inbox).glob("DataPack_*.json"):
        try:
            dp = load_datapack(p)
        except (ValueError, KeyError, json.JSONDecodeError):
            continue
        if trade_date is not None and dp.trade_date != trade_date:
            continue
        if after is not None and dp.trade_date <= after:
            continue
        if best is None or dp.generated_at > best[0]:
            best = (dp.generated_at, p)
    return best[1] if best else None
