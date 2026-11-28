from datetime import date
from pathlib import Path

from agent.ingest.cnyes import parse_cnyes_history
from agent.ingest.yahoo import parse_yahoo_chart

V = Path(__file__).parent / "fixtures" / "vendor"


def test_parse_yahoo_chart():
    s = parse_yahoo_chart((V / "yahoo_2330_TW.json").read_bytes())
    assert len(s.dates) == 6 and s.dates[-1] == date(2026, 10, 22)
    assert (s.close[-1], s.adj[-1], s.volume[-1]) == (2385.0, 2385.0, 22930116)


def test_parse_cnyes_history():
    c = parse_cnyes_history((V / "cnyes_OTC01.json").read_bytes())
    assert c[date(2026, 10, 22)] == 381.69 and len(c) == 7
