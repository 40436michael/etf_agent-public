"""A stand-in for the contest portal: a minimal copy of the /docs page as seen on 10/23 and its JSON API.

Installed with `context.route`, so the real portal code runs unchanged against it without any network.
"""
import json
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Route

BASE = "https://fundaiagent.esun-ai-challenge.tw"

DOCS = """<!doctype html><html lang="zh-TW"><head><meta charset="utf-8"><title>文件繳交 — 玉山 AI 挑戰賽</title></head>
<body>
<section><h3>ETF 投資策略說明文件</h3><input type="file" accept=".pdf,application/pdf">
  <button type="button">上傳說明文件</button></section>
<section id="dplan"><h3>每日上傳（D-Plan）</h3>@JSON_INPUT@
  <button id="upload" type="button">@UPLOAD_LABEL@</button></section>
<section id="result"><h3>檢核結果</h3><div id="verdict">尚未上傳 · 上傳後於此顯示檢核結果</div>
  <button id="submit" type="button"@SUBMIT_DISABLED@>@SUBMIT_LABEL@</button></section>
<script>
const verdict = document.querySelector('#verdict');
document.querySelector('#upload').addEventListener('click', async () => {
  @CONFIRM@
  const input = document.querySelector('input[accept*="json"]');
  if (!input || !input.files.length) return;
  const body = await input.files[0].text();
  const r = await fetch('/api/submissions/dplan/validate/', {method: 'POST', body});
  verdict.textContent = (await r.json()).verdict;
});
async function send() {
  const r = await fetch('/api/submissions/dplan/', {method: 'POST', body: '{}'});
  if (r.ok) verdict.textContent += ' · 已送出';
}
document.querySelector('#submit').addEventListener('click', async () => {
  @CONFIRM@
  const label = '@DOM_CONFIRM@';
  if (!label) return send();
  const box = document.createElement('div');
  box.setAttribute('role', 'dialog');
  box.innerHTML = '<p>送出後不能撤回</p><button type="button">取消</button><button type="button">' + label + '</button>';
  box.lastChild.addEventListener('click', () => { box.remove(); send(); });
  document.body.appendChild(box);
});
</script></body></html>"""


@dataclass
class FakePortal:
    logged_in: bool = True
    window_open: bool = False
    trading_day: str | None = None
    rehearsal_open: bool = False
    rehearsal_day: str = "2026-10-27"
    dplan_status: str = "missing"
    attempts_used: int = 0
    submitted_at: str | None = None
    verdict_text: str = "檢核通過，待送出"
    has_json_input: bool = True
    native_confirm: bool = False           # the buttons ask through the browser's own confirm() first
    dom_confirm: str = ""                  # 送出繳交 opens an in-page dialog whose OK button has this label
    signin_delay_s: float = 0.0            # after /docs loads, the API answers 401 this long (the SPA signing in)
    loaded_at: float = 0.0
    datapack: str = "{}"
    uploads: int = 0
    received: int = 0
    orders_pages: list[dict] = field(default_factory=list)     # /api/portfolio/orders/, page 1 first
    trades_pages: list[dict] = field(default_factory=list)     # /api/portfolio/trades/, page 1 first

    def today(self) -> dict:
        state = "open" if self.window_open else ("non_trading_day" if not self.trading_day else "closed")
        return {
            "date": "2026-10-27", "day": None, "is_trading_day": bool(self.trading_day),
            "window": {"open": "19:30", "close": "08:55", "is_open": self.window_open, "state": state,
                       "opens_at": None, "closes_at": None, "trading_day": self.trading_day},
            "prospectus": {"window": {"opens_at": "2026-10-20T18:00:00+08:00", "closes_at": "2026-10-26T23:59:00+08:00",
                                      "is_open": True, "state": "open"},
                           "status": "missing", "submitted_at": None, "submission_id": None, "file_name": None,
                           "size_bytes": None, "max_bytes": 5242880},
            "rehearsal": {"state": "open" if self.rehearsal_open else "closed", "opens_at": "2026-10-23T20:30:00+08:00",
                          "closes_at": "2026-10-26T00:00:00+08:00", "trading_day": self.rehearsal_day},
            "dplan": {"status": self.dplan_status, "submitted_at": self.submitted_at, "submission_id": None,
                      "attempts_used": self.attempts_used, "attempts_remaining": 25 - self.attempts_used},
        }

    def docs(self) -> str:
        rehearsal_only = self.rehearsal_open and not self.window_open
        fill = {"@JSON_INPUT@": '<input type="file" accept=".json,application/json">' if self.has_json_input else "",
                "@UPLOAD_LABEL@": "上傳試繳檔案" if rehearsal_only else "上傳檔案",
                "@SUBMIT_LABEL@": "送出繳交" if self.window_open else "試繳期間不收件",
                "@SUBMIT_DISABLED@": "" if self.window_open else " disabled",
                "@CONFIRM@": "if (!window.confirm('確定嗎？')) return;" if self.native_confirm else "",
                "@DOM_CONFIRM@": self.dom_confirm}
        html = DOCS
        for k, v in fill.items():
            html = html.replace(k, v)
        return html

    def handle(self, route: Route) -> None:
        req = route.request
        path = req.url[len(BASE):].split("?")[0]
        if path.startswith("/api/") and (not self.logged_in or time.monotonic() - self.loaded_at < self.signin_delay_s):
            return route.fulfill(status=401 if self.logged_in else 403, content_type="application/json",
                                 body=json.dumps({"detail": "Authentication credentials were not provided."}))
        if path == "/docs":
            self.loaded_at = time.monotonic()
            return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=self.docs())
        if path == "/api/context/":
            return self._json(route, {"team": {"name": "TEAM_11291", "id": 210}})
        if path == "/api/submissions/today/":
            return self._json(route, self.today())
        if path == "/api/data-pack/":
            kind = "text/html; charset=utf-8" if self.datapack.lstrip().startswith("<") else "application/json"
            return route.fulfill(status=200, content_type=kind, body=self.datapack)
        if path == "/api/portfolio/orders/":
            n = int(parse_qs(urlsplit(req.url).query).get("page", ["1"])[0])
            return self._json(route, self.orders_pages[n - 1])
        if path == "/api/portfolio/trades/":
            n = int(parse_qs(urlsplit(req.url).query).get("page", ["1"])[0])
            return self._json(route, self.trades_pages[n - 1])
        if path == "/api/submissions/dplan/validate/" and req.method == "POST":
            self.uploads += 1
            return self._json(route, {"verdict": self.verdict_text})
        if path == "/api/submissions/dplan/" and req.method == "POST":
            if not self.window_open:
                return route.fulfill(status=400, content_type="application/json", body='{"detail": "closed"}')
            self.received += 1
            self.attempts_used += 1
            self.dplan_status, self.submitted_at = "submitted", "2026-10-27T19:40:00+08:00"
            return self._json(route, {"ok": True})
        return route.fulfill(status=404, content_type="text/plain", body="not found")

    @staticmethod
    def _json(route: Route, obj: dict) -> None:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(obj, ensure_ascii=False))

    def install(self, context) -> None:
        context.route(BASE + "/**", self.handle)
