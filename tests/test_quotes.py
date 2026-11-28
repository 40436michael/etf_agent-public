import hashlib
import json
import threading
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from agent.ingest.http import http_get, needs_relaxed_tls
from agent.ingest.quotes import StaleData, parse_tpex_daily_close, parse_twse_stock_day_all
from agent.ingest.snapshots import latest_snapshot, save_snapshot
from agent.timeutil import TPE

FIX = Path(__file__).parent / "fixtures" / "quotes"
D = date(2026, 10, 22)


def test_parse_twse():
    q = parse_twse_stock_day_all((FIX / "twse_stock_day_all.json").read_bytes(), D)
    assert q["2330"].close == 2385.0 and q["2330"].volume == 29796590 and q["2330"].value == 71536783195.0
    assert q["2330"].change == -35.0 and q["2330"].day == D
    assert q["00625K"].close is None and q["00625K"].volume == 0     # 當天沒有成交


def test_parse_tpex():
    q = parse_tpex_daily_close((FIX / "tpex_daily_close.json").read_bytes(), D)
    assert q["5274"].close == 16010.0 and q["5274"].value == 4524227688.0 and q["5274"].volume == 277570
    assert q["3529"].change == -105.0


def test_stale_date_raises():
    with pytest.raises(StaleData):
        parse_twse_stock_day_all((FIX / "twse_stock_day_all.json").read_bytes(), date(2026, 10, 23))


def test_save_snapshot(tmp_path):
    s = save_snapshot(tmp_path, "twse.stock_day_all", "https://x.test/a", "twse",
                      datetime(2026, 10, 22, 18, 30, tzinfo=TPE), b"[1]")
    assert s.path.read_bytes() == b"[1]" and s.sha256 == hashlib.sha256(b"[1]").hexdigest()
    assert s.path.parent.name == "20261022" and s.path.name.startswith("twse.stock_day_all__")
    line = json.loads((tmp_path / "index.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert line["key"] == "twse.stock_day_all" and line["content_as_of"] == "2026-10-22T18:30:00+08:00"


def test_latest_snapshot(tmp_path):
    for key, day in (("mops.revenue.sii0.202608", 31), ("mops.revenue.sii0.202609", 30)):
        save_snapshot(tmp_path, key, f"https://x.test/{key}", "mops", datetime(2026, 9 if day == 30 else 8, day, 23, 59, tzinfo=TPE), b"x")
    s = latest_snapshot(tmp_path, "mops.revenue")
    assert s.key == "mops.revenue.sii0.202609" and s.path.exists()
    assert latest_snapshot(tmp_path, "twse.t86") is None


def test_relaxed_tls_hosts():
    # 這些主機的憑證缺 Subject Key Identifier，Python 3.13 起嚴格模式會拒絕（10/23 實測）
    assert needs_relaxed_tls("openapi.twse.com.tw") and needs_relaxed_tls("mopsov.twse.com.tw")
    assert needs_relaxed_tls("www.tpex.org.tw")
    assert not needs_relaxed_tls("query1.finance.yahoo.com") and not needs_relaxed_tls("openapi.taifex.com.tw")


def test_http_get_retries_on_503():
    calls = {"n": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls["n"] += 1
            code, body = (503, b"busy") if calls["n"] == 1 else (200, b"fine")
            self.send_response(code)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert http_get(f"http://127.0.0.1:{srv.server_port}/x", tries=3, backoff=0.01) == b"fine"
        assert calls["n"] == 2
    finally:
        srv.shutdown()
