import json
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import agent.ingest.taifex as tx
from agent.ingest.http import http_post_json
from agent.ingest.taifex import FuturesNight, fetch_txf, parse_mis_night

ASOF, TRADE = date(2026, 10, 27), date(2026, 10, 28)


def mis(*rows) -> bytes:
    return json.dumps({"RtCode": "0", "RtMsg": "", "RtData": {"QuoteList": list(rows)}}).encode()


def row(symbol, last="45654.00", ref="46234.00", cdate="20261027", ctime="045959"):
    return {"SymbolID": symbol, "CLastPrice": last, "CRefPrice": ref, "CDate": cdate, "CTime": ctime}


def test_the_closed_near_month_night_session():
    body = mis(row("TXF-P", last="", ref="46041.43", ctime=""), row("TXFK6-M"), row("TXFL6-M", last="45745.00", ref="46362.00"))
    assert parse_mis_night(body, TRADE, ASOF) == FuturesNight(TRADE, 46234.0, 45654.0, 45654.0 / 46234.0 - 1)


def test_a_session_still_trading_is_not_a_close():                  # the 19:30 run sees the night half done
    assert parse_mis_night(mis(row("TXFK6-M", ctime="192959")), TRADE, ASOF) is None


def test_a_night_that_follows_an_earlier_day_is_stale():            # e.g. day 1 after the typhoon and the holiday
    assert parse_mis_night(mis(row("TXFK6-M", cdate="20261022")), TRADE, ASOF) is None


def test_fetch_keeps_the_answer_as_a_taifex_snapshot(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(tx, "http_post_json", lambda url, payload, **kw: sent.append((url, payload)) or mis(row("TXFK6-M")))
    night, snaps = fetch_txf(TRADE, tmp_path, ASOF)
    assert night.gap_pct < 0 and night.day == TRADE
    assert sent[0][0] == tx.MIS_URL and sent[0][1]["MarketType"] == "1" and sent[0][1]["CID"] == "TXF"
    assert snaps[0].key == "taifex.mis_quotes.20261028" and snaps[0].authority == "taifex"


def test_http_post_json_sends_the_payload():
    got = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            got["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            got["type"] = self.headers["Content-Type"]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok": 1}')

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert http_post_json(f"http://127.0.0.1:{srv.server_port}/q", {"CID": "TXF"}) == b'{"ok": 1}'
        assert got == {"body": {"CID": "TXF"}, "type": "application/json"}
    finally:
        srv.shutdown()


def test_a_night_older_than_a_weekday_without_trading_is_stale():   # day 1: 10/23 typhoon, 10/26 holiday
    assert parse_mis_night(mis(row("TXFK6-M", cdate="20261022")), date(2026, 10, 27), date(2026, 10, 22)) is None


def test_monday_uses_the_friday_night():
    night = parse_mis_night(mis(row("TXFK6-M", cdate="20261030")), date(2026, 11, 2), date(2026, 10, 30))
    assert night is not None and night.day == date(2026, 11, 2)
