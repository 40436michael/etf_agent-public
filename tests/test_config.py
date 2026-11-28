from datetime import datetime, timedelta

from agent.config import load_paths, load_rules, load_strategy
from agent.timeutil import TPE, iso, parse_iso
from agent.universe import load_universe


def test_rules_values():
    r = load_rules()
    assert r["weight_cap"] == {"default": 0.10, "2330": 0.25}
    assert (r["fee_rate"], r["sell_tax_rate"], r["lot_size"]) == (0.001425, 0.003, 1000)
    assert r["schema_caps"]["observations"] == 100 and r["schema_caps"]["reason_refs"] == 5
    assert len(r["trading_days"]) == 24 and str(r["trading_days"][-1]) == "2026-11-27"
    assert len(r["active_etfs"]) == 30 and "00981A" in r["active_etfs"]


def test_strategy_values():
    s = load_strategy()
    assert s["regimes"]["risk_on"]["beta"] == [1.15, 1.25]
    assert s["regimes"]["risk_off"]["cash"] == [0.08, 0.15]
    assert s["add_cap"]["2330"] == 0.235
    for reg in ("risk_on", "neutral", "risk_off"):
        assert abs(sum(w[reg] for w in s["factor_weights"].values()) - 1) < 1e-9
    assert abs(sum(s["revenue_subweights"].values()) - 1) < 1e-9
    assert s["liquidity"]["any_min_ntd"] == 100_000_000 and s["liquidity"]["core_min_ntd"] == 300_000_000


def test_universe_theme_groups():
    u = load_universe()
    assert len(u) == 150 and sum(x.is_ai for x in u.values()) == 90
    assert len({x.theme_group for x in u.values()}) == 12
    assert u["2330"].theme_group == "晶圓與封測" and u["2412"].theme_group == "電信與公用"


def test_time_format():
    assert iso(datetime(2026, 10, 26, 19, 30, 5, 123456, tzinfo=TPE)) == "2026-10-26T19:30:05+08:00"
    assert parse_iso("2026-10-22T16:12:09.472317+08:00").utcoffset() == timedelta(hours=8)


def test_paths_created(tmp_path):
    cfg = tmp_path / "paths.yaml"
    cfg.write_text(f"data_dir: {tmp_path.as_posix()}/d\n", encoding="utf-8")
    p = load_paths(cfg)
    assert p.inbox_dir.is_dir() and p.work_dir.is_dir() and p.work_dir.parent == p.data_dir
