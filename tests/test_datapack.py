import json
from datetime import date
from pathlib import Path

import pytest

from agent.ingest.datapack import SettlementMissing, find_latest_datapack, load_datapack, require_settled

FIX = Path(__file__).parent / "fixtures" / "datapack"


def test_regular_pack():
    dp = load_datapack(FIX / "spec_3_1.json")
    assert dp.settled and dp.account.nav_tradable == 999795141.0
    assert len(dp.tradable_shares) == 22 and dp.tradable_shares["2330"] == 73000


def test_day1_pack():
    dp = load_datapack(FIX / "spec_3_2a.json")
    assert dp.settled and dp.is_day1 and dp.account.cash == 1_000_000_000.0 and dp.holdings == ()


def test_settlement_missing():
    dp = load_datapack(FIX / "spec_3_2b.json")
    assert not dp.settled and dp.holdings is None
    with pytest.raises(SettlementMissing):
        require_settled(dp)


def test_real_beta_pack():
    dp = load_datapack(FIX / "DataPack_210_2026-10-23.json")
    assert dp.team_id == "TEAM_11291" and not dp.settled and dp.violations == 1
    assert dp.generated_at.microsecond == 472317


def test_receivable_only_row():
    dp = load_datapack(FIX / "spec_3_1_receivable.json")
    assert "6669" not in dp.tradable_shares and dp.receivable_only == ("6669",)
    assert len(dp.tradable_shares) == 21


def test_find_latest(tmp_path):
    a = json.loads((FIX / "spec_3_2a.json").read_text(encoding="utf-8"))
    (tmp_path / "DataPack_210_2026-10-27.json").write_text(json.dumps(a), encoding="utf-8")
    a["generated_at"] = "2026-10-27T05:30:00+08:00"
    (tmp_path / "DataPack_210_2026-10-27 (1).json").write_text(json.dumps(a), encoding="utf-8")
    assert find_latest_datapack(tmp_path, date(2026, 10, 27)).name == "DataPack_210_2026-10-27 (1).json"
