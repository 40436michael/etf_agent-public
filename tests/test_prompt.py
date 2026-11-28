import re
from datetime import date

import pandas as pd
import pytest

from agent.config import load_rules, load_strategy
from agent.day import prepare_day
from agent.prompt.build import build_packet, build_system_prompt, packet_extras, prompt_hashes, resume_message
from agent.risk.gate import GateError
from agent.timeutil import iso
from tests.world_helpers import NOW, fixture_fetchers, make_world, write_pack

BUDGET = {"budget": 0.16, "per_name": 0.03, "tsmc_per_name": 0.02, "max_new": 4, "max_drop": 3}


@pytest.fixture
def day1_world(tmp_path):
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    day = prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW)
    extras = packet_extras(day, mode="prelim", anchor_label="所選盤勢的基準組合 × f",
                           allowed_regimes=("neutral", "risk_off", "risk_on"), cash_range=(0.0922, 0.1667),
                           budget=BUDGET)
    return day, extras


@pytest.fixture
def sox_missing_day(tmp_path):
    """The as-of day's SOX close never came: the intl fetch failed and the panel had no value either."""
    paths, frame, taiex = make_world(tmp_path, date(2026, 10, 22), {}, date(2026, 10, 22))
    f = paths.history_dir / "market_panel.csv"
    panel = pd.read_csv(f, index_col=0)
    panel.iloc[-1, panel.columns.get_loc("SOX")] = float("nan")
    panel.to_csv(f)
    write_pack(tmp_path, "spec_3_2a.json", team_id="TEAM_11291", trade_date="2026-10-27")
    return prepare_day(date(2026, 10, 27), paths, fixture_fetchers(frame, taiex), NOW)


def test_a_regime_signal_without_data_raises_an_alert(sox_missing_day):
    day = sox_missing_day
    assert day.regime.missing == ("sox_5d",)
    assert any(t == "盤勢訊號缺資料" and "費半 5 日" in m and "2026-10-22" in m for t, m, _ in day.alerts)


def test_no_regime_alert_when_every_signal_has_its_data(day1_world):
    assert not any(t == "盤勢訊號缺資料" for t, _, _ in day1_world[0].alerts)


def test_the_packet_says_which_signals_scored_zero_for_want_of_data(sox_missing_day, day1_world):
    """11/1: Claude read a missing OTC signal's 0 as neutral and wrote that the bearish threshold was not reached."""
    extras = packet_extras(sox_missing_day, mode="prelim", anchor_label="所選盤勢的基準組合 × f",
                           allowed_regimes=("neutral", "risk_off", "risk_on"), cash_range=(0.0922, 0.1667),
                           budget=BUDGET)
    assert "- 缺資料：費半 5 日" in build_packet(sox_missing_day, extras)
    assert "缺資料：" not in build_packet(*day1_world)


def test_packet_is_deterministic(day1_world):
    day, extras = day1_world
    a, b = build_packet(day, extras), build_packet(day, extras)
    assert a == b and prompt_hashes("s", a) == prompt_hashes("s", b)


def test_packet_sections_in_order(day1_world):
    text = build_packet(*day1_world)
    heads = [f"## {i}." for i in range(1, 10)]
    assert [text.index(h) for h in heads] == sorted(text.index(h) for h in heads)


def test_packet_size_budget(day1_world):        # §5.2：≤1.2 萬 token；字元數當上限
    assert len(build_packet(*day1_world)) <= 20_000


def test_system_prompt_comes_from_the_yaml():
    s = build_system_prompt(load_rules(), load_strategy())
    assert "9%" in s and "23.5%" in s and "16%" in s and len(s) <= 9_000


def test_no_run_time_in_the_prompt(day1_world):
    day, extras = day1_world
    text = build_packet(day, extras)
    assert iso(day.now)[:16] not in text and not re.search(r"T\d\d:\d\d", text)


def test_resume_message_lists_each_error():
    msg = resume_message([GateError("E_TILT", "tilt/3001", 0.05, "≤ 3%", "縮小 3001 的偏離")])
    assert "E_TILT" in msg and "tilt/3001" in msg and "縮小 3001 的偏離" in msg


def test_system_prompt_keeps_codes_and_ranges_out_of_the_prose():
    """10/27: Claude wrote 「依stk.3661」 and the 9.22%–16.67% choice range into the D-Plan's prose."""
    s = build_system_prompt(load_rules(), load_strategy())
    assert "不要在 logic、counter_evidence 裡寫事實代號" in s and "不要寫目標現金範圍的上下限" in s
    assert len(s) <= 9_000
