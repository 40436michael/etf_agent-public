"""After a D-Plan goes in, one Discord message lists the orders of the version that stands, as the platform's
當日委託明細 shows them (user 11/3)."""
from datetime import date

from agent.journal import load_journal
from agent.risk.simulate import derive_orders
from tests.test_lag_offense import _evening

TITLE = "D-Plan 已上傳：委託明細"


def test_the_evening_lists_the_orders_of_the_version_that_went_in(tmp_path, monkeypatch, quiet_notifications):
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch, ranked=False)
    out = rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=portal, llm=False)
    rec = load_journal(paths.memory_dir)[-1]
    [(level, _, msg)] = [n for n in quiet_notifications if n[1] == TITLE]
    assert level == "info" and "2026-10-28" in msg and "程式版" in msg
    day = rd.prepare_day(date(2026, 10, 28), paths, fetchers, now)
    orders = sorted(derive_orders(rec["holdings"], day.dp.tradable_shares), key=lambda o: o.ticker)
    lines = [l for l in msg.splitlines() if l.startswith(("買進", "賣出"))]
    assert out.status == "ok" and orders and f"共 {len(orders)} 筆" in msg
    assert lines == [f"{'買進' if o.side == 'BUY' else '賣出'} {o.ticker} {day.universe[o.ticker].name if o.ticker in day.universe else ''} "
                     f"{o.shares // 1000} 張".replace("  ", " ") for o in orders]


def test_no_list_when_nothing_was_sent(tmp_path, monkeypatch, quiet_notifications):
    rd, paths, fetchers, portal, now = _evening(tmp_path, monkeypatch, ranked=False)
    rd.run_prelim(date(2026, 10, 28), paths, fetchers, now, portal=None, llm=False)
    assert not [n for n in quiet_notifications if n[1] == TITLE]


def test_a_morning_version_that_goes_in_lists_its_orders(tmp_path, quiet_notifications):
    import agent.run_daily as rd
    from agent.day import _read_panel, prepare_day
    from tests.llm_helpers import FakeRunner, decision_for, ok
    from tests.test_morning import MORNING, _day2_world, iq
    from tests.world_helpers import NOW, FakeFlowPortal, fixture_fetchers
    paths, frame, taiex, decision = _day2_world(tmp_path)
    rd.run_prelim(date(2026, 10, 28), paths, fixture_fetchers(frame, taiex), NOW, runner=FakeRunner([ok(decision)]),
                  llm=True)
    quiet_notifications.clear()
    sox = float(_read_panel(paths.history_dir / "market_panel.csv")["SOX"].dropna().iloc[-1])
    fetchers = fixture_fetchers(frame, taiex, intl={"^SOX": iq("^SOX", -0.04, close=sox * 0.96)})
    runner = FakeRunner([ok(decision_for(prepare_day(date(2026, 10, 28), paths, fetchers, MORNING, mode="final")))])
    portal = FakeFlowPortal(window_open=True, trading_day="2026-10-28")
    rd.run_final(date(2026, 10, 28), paths, fetchers, MORNING, portal=portal, runner=runner, sleep_fn=lambda s: None,
                 llm=True)
    [(_, _, msg)] = [n for n in quiet_notifications if n[1] == TITLE]
    assert msg.startswith("2026-10-28 清晨 LLM 版") and "共 " in msg
