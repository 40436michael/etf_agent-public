"""The official share formula, lot-midpoint target weights, and post-trade portfolio simulation."""
import math
from dataclasses import dataclass


def official_target_shares(target_weight: float, nav_tradable: float, prev_close: float, lot: int = 1000) -> int:
    """floor(target_weight × nav ÷ price ÷ lot) × lot (D-Plan 撰寫指南 §⑥)."""
    return math.floor(target_weight * nav_tradable / prev_close / lot) * lot


def lots_for_weight(weight: float, prev_close: float, nav_tradable: float,
                    cap: float | None = None, lot: int = 1000) -> int:
    """Nearest whole lot for a weight; stepped down until the lot value fits under `cap`."""
    k = math.floor(weight * nav_tradable / (prev_close * lot) + 0.5)
    if cap is not None:
        while k > 0 and k * lot * prev_close / nav_tradable > cap:
            k -= 1
    return max(k, 0)


def lot_midpoint_weight(lots: int, prev_close: float, nav_tradable: float, lot: int = 1000) -> float:
    """Weight of k + 0.5 lots, so the official formula always lands on exactly k lots (§5.5)."""
    if lots == 0:
        return 0.0
    return (lots + 0.5) * lot * prev_close / nav_tradable


@dataclass(frozen=True)
class Order:
    ticker: str
    side: str        # 'BUY' | 'SELL'
    shares: int


def derive_orders(target_shares: dict[str, int], current_shares: dict[str, int]) -> list[Order]:
    """One order per non-zero difference; sells first, then buys, each by ticker."""
    sells, buys = [], []
    for t in sorted(set(target_shares) | set(current_shares)):
        diff = target_shares.get(t, 0) - current_shares.get(t, 0)
        if diff > 0:
            buys.append(Order(t, "BUY", diff))
        elif diff < 0:
            sells.append(Order(t, "SELL", -diff))
    return sells + buys


@dataclass(frozen=True)
class SimResult:
    cash_after: float
    nav_after: float
    buy_value: float
    sell_value: float
    fees: float
    taxes: float
    cash_ratio_after: float
    gross_trade_ratio: float      # (buys + sells) ÷ pre-trade NAV
    net_buy_ratio: float          # (buys − sells) ÷ pre-trade NAV
    shares_after: dict[str, int]
    weights_after: dict[str, float]
    holdings_count_after: int


def simulate(cash: float, current_shares: dict[str, int], prev_close: dict[str, float],
             orders: list[Order], fee_rate: float, sell_tax_rate: float) -> SimResult:
    """Apply orders at the previous close, charging fees on both sides and tax on sells."""
    nav_before = cash + sum(n * prev_close[t] for t, n in current_shares.items())
    shares = dict(current_shares)
    buy_value = sell_value = 0.0
    for o in orders:
        value = o.shares * prev_close[o.ticker]
        if o.side == "BUY":
            buy_value += value
            shares[o.ticker] = shares.get(o.ticker, 0) + o.shares
        else:
            sell_value += value
            shares[o.ticker] = shares.get(o.ticker, 0) - o.shares
    fees = (buy_value + sell_value) * fee_rate
    taxes = sell_value * sell_tax_rate
    cash_after = cash - buy_value + sell_value - fees - taxes
    shares_after = {t: n for t, n in shares.items() if n != 0}
    nav_after = cash_after + sum(n * prev_close[t] for t, n in shares_after.items())
    weights = {t: n * prev_close[t] / nav_after for t, n in shares_after.items()} if nav_after else {}
    return SimResult(
        cash_after=cash_after,
        nav_after=nav_after,
        buy_value=buy_value,
        sell_value=sell_value,
        fees=fees,
        taxes=taxes,
        cash_ratio_after=cash_after / nav_after if nav_after else 0.0,
        gross_trade_ratio=(buy_value + sell_value) / nav_before if nav_before else 0.0,
        net_buy_ratio=(buy_value - sell_value) / nav_before if nav_before else 0.0,
        shares_after=shares_after,
        weights_after=weights,
        holdings_count_after=sum(1 for n in shares_after.values() if n > 0),
    )
