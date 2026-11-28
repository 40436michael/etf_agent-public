"""The rank rule (design §6.5, from week 2): where we stand against our group's 6th place decides the day's
concentration, beta target, turnover cap and stance. Hard-coded rules; Claude never chooses the mode.

z = the gain we need ÷ (daily tracking error × √trading days left). The gain needed aims at where the 6th place
will be at the end (`project_hurdle`, from 11/2): its lead over the group's median grows about as √days (10/27
simulation), so that lead × √(all days ÷ days settled), plus our gap to the median; without it, the gap to today's
6th place.
"""
import copy
import json
import math
import statistics
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path

NAV_KEYS = ("nav", "aum", "net_asset_value", "total_value", "nav_value", "value")


@dataclass(frozen=True)
class RankState:
    mode: str                 # off (before the start), near, lag, lead
    z: float | None
    our_nav: float | None
    nav6: float | None
    te: float | None
    remaining: int
    note: str | None
    need: float | None = None   # the gain that reaches the projected final 6th place; None under the plain gap

    def as_record(self) -> dict:
        return asdict(self)


def _row(row: dict) -> tuple[str | None, object, str | None, float | None]:
    team = row.get("team") if isinstance(row.get("team"), dict) else {}
    name = team.get("name") or row.get("team_name") or (row.get("team") if isinstance(row.get("team"), str) else None) \
        or row.get("name")
    group = team.get("group") or row.get("group") or row.get("group_name")
    nav = None
    for source in (row, row.get("metrics") or {}, row.get("stats") or {}):
        nav = next((float(source[k]) for k in NAV_KEYS if isinstance(source.get(k), (int, float))), None)
        if nav is not None:
            break
    return name, team.get("id", row.get("team_id")), group, nav


def _group_navs(payload: dict) -> tuple[float, list[float]] | None:
    """(our NAV, every NAV in our group, highest first); None when the board does not show us."""
    me = (payload.get("context") or {}).get("team") or {}
    rows = [_row(r) for r in payload.get("results") or [] if isinstance(r, dict)]
    ours = next((r for r in rows if r[3] is not None and (r[0] == me.get("name") or (r[1] is not None and r[1] == me.get("id")))), None)
    if ours is None:
        return None
    group = ours[2] or me.get("group")
    return ours[3], sorted((r[3] for r in rows if r[3] is not None and (r[2] is None or group is None or r[2] == group)),
                           reverse=True)


def parse_ranking(payload: dict, cut: int) -> tuple[float, float] | None:
    """(our NAV, the NAV of our group's `cut`-th place) from /api/ranking/ rows and /api/context/; None when the
    board does not show us, a group of at least `cut` teams, or NAVs. Since 10/27 the portal serves rows like
    {team: "TEAM_11291", group: "student", rank, group_rank, cum_return (in %), aum} and context.team {id, name, group}."""
    got = _group_navs(payload)
    if got is None:
        return None
    our, navs = got
    return (our, navs[cut - 1]) if len(navs) >= cut else None


def load_boards(folder: Path) -> list[dict]:
    """The boards the evening runs kept (runs/ranking/<time>.json), oldest first; an unreadable file is skipped."""
    out = []
    for f in sorted(Path(folder).glob("*.json")):
        try:
            board = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(board, dict):
            out.append(board)
    return out


def board_marks(boards: list[dict], cut: int) -> dict[str, tuple[float, float]]:
    """(our NAV, the `cut`-th place's NAV) per settled day (meta.date); a later board for the same day replaces an
    earlier one, so a board read twice adds no second mark."""
    marks = {}
    for b in boards:
        day = (b.get("meta") or {}).get("date")
        if day and (parsed := parse_ranking(b, cut)):
            marks[str(day)] = parsed
    return marks


def _tracking_error(marks: dict[str, tuple[float, float]], cfg: dict) -> float:
    """The daily spread between our return and the 6th place's, once there are enough days; the initial value before.
    Every kept board counts, those from before the rule started too."""
    seq = [marks[d] for d in sorted(marks)]
    diffs = [(a2 / a1 - 1) - (b2 / b1 - 1) for (a1, b1), (a2, b2) in zip(seq, seq[1:])]
    if len(diffs) < cfg["te_min_days"]:
        return cfg["te_daily"]
    return statistics.stdev(diffs) or cfg["te_daily"]


def previous_rank_mode(journal: list[dict]) -> str | None:
    """The mode of the last record that has one (the caller passes the journal before the trade date)."""
    return next(((r.get("rank") or {}).get("mode") for r in reversed(journal) if (r.get("rank") or {}).get("mode")), None)


def rank_state(payload: dict | None, boards: list[dict], trading_days: list[date], trade_date: date,
               cfg: dict, asof: date | None = None, prev_mode: str | None = None) -> RankState:
    """`payload` is tonight's board; `boards` every board kept so far (for the tracking error). `asof` is the
    DataPack's as-of day, the day the board should be settled to: the calendar's day before the trade date is wrong
    after an unscheduled closure (10/23's typhoon), and would take a current board for a stale one. `prev_mode` is the
    last run's mode: once lagging, the mode holds until z falls below the lag exit (11/3 offense §3.3), and a board
    that cannot be read does not end it."""
    state = _rank_state(payload, boards, trading_days, trade_date, cfg, asof)
    if prev_mode == "lag" and state.mode != "off" and (state.z is None or state.z >= cfg["lag"]["exit_z"]):
        return replace(state, mode="lag", note=state.note and state.note.replace("維持原策略", "前一輪是落後模式，維持落後"))
    return state


def _rank_state(payload: dict | None, boards: list[dict], trading_days: list[date], trade_date: date,
                cfg: dict, asof: date | None) -> RankState:
    remaining = max(1, sum(1 for d in trading_days if d >= trade_date))
    if trade_date < date.fromisoformat(str(cfg["start"])):
        return RankState("off", None, None, None, None, remaining, None)
    board_day = ((payload or {}).get("meta") or {}).get("date")
    settled = asof or max((d for d in trading_days if d < trade_date), default=None)
    if board_day and settled and str(board_day) != str(settled):       # yesterday's NAVs would misstate the gap
        return RankState("near", None, None, None, None, remaining,
                         f"排行榜還停在 {board_day}（應為 {settled}），維持原策略")
    parsed = parse_ranking(payload, cfg["group_cut"]) if payload else None
    if parsed is None:
        return RankState("near", None, None, None, None, remaining, "排行榜讀不到或格式無法解析，維持原策略")
    our, nav6 = parsed
    marks = board_marks(list(boards) + [payload], cfg["group_cut"])
    te = _tracking_error({d: m for d, m in marks.items() if settled is None or d <= str(settled)}, cfg)
    elapsed = sum(1 for d in trading_days if d < trade_date)
    need = None
    if cfg.get("project_hurdle") and elapsed:
        median = statistics.median(_group_navs(payload)[1])
        need = (nav6 - median) / our * math.sqrt(len(trading_days) / elapsed) + (median - our) / our
    z = (need if need is not None else (nav6 - our) / our) / (te * math.sqrt(remaining))
    mode = "lag" if z > cfg["lag_z"] else "lead" if z < cfg["lead_z"] else "near"
    return RankState(mode, z, our, nav6, te, remaining, None, need)


def rank_overlay(strategy: dict, mode: str) -> dict:
    """The day's strategy under the rank rule; near and off leave it as loaded."""
    if mode not in ("lag", "lead"):
        return strategy
    s = copy.deepcopy(strategy)
    rule = s["rank_rule"][mode]
    s["structure"]["core_count"], s["structure"]["core_weight"] = list(rule["core_count"]), list(rule["core_weight"])
    for name, reg in s["regimes"].items():
        if mode == "lag":                # 11/3 進攻版：盤勢只影響排名，結構一律用落後的這一組，不設 beta 目標
            reg.update({k: (list(v) if isinstance(v, list) else v) for k, v in rule["structure"].items()})
            reg["tsmc"], reg["stance"], reg["beta"] = list(rule["tsmc"]), rule["stance"], None
        else:
            reg["beta"] = [b + (1 - b) * rule["beta_toward_one"] for b in reg["beta"]]
            reg["turnover"] = rule["turnover"]
            reg["stance"] = rule["stance"]
    s["top10_min"] = rule.get("top10_min", s["top10_min"])
    if mode == "lag":
        s["active_share"]["min_diff_names"] = rule["min_diff_names"]
        s["structure"]["tail_fixed"] = rule["tail_weight"]
        s["structure"]["fill_leftover"] = True                  # the ideal spends its whole budget (spec §3.1)
        s["structure"]["refill_cash"] = True                    # and so does the book, once cash runs above its band
        s["structure"]["core_keep"] = dict(rule["core_keep"])   # a held core in the top 18 keeps its slot (11/11 §3.2)
        s["theme_group_cap"]["risk_off"] = s["theme_group_cap"]["default"]
        s["high_vol"]["cap"] = rule["high_vol_cap"]
        s["drawdown"]["stage1_dd"] = s["drawdown"]["stage2_dd"] = 9.99      # no drawdown cuts while behind
        s["regime_change_turnover"] = min(s["regime_change_turnover"], rule["structure"]["turnover"])
        s["last_days_open"] = True                              # 11/25–26 still trade; the final day does not
    else:
        s["event_day_turnover"] = min(s["event_day_turnover"], rule["turnover"])
    return s
