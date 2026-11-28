"""HTTP GET (and a JSON POST) with a browser User-Agent, retries, per-host spacing and the TWSE TLS workaround."""
import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
RETRY_CODES = {429, 500, 502, 503, 504}
# Hosts whose certificates lack a Subject Key Identifier (checked 2026-10-23); TAIFEX, Yahoo, cnyes pass.
RELAXED_TLS_SUFFIXES = ("twse.com.tw", "tpex.org.tw")

_last_call: dict[str, float] = {}
_lock = threading.Lock()


def needs_relaxed_tls(host: str) -> bool:
    return host.endswith(RELAXED_TLS_SUFFIXES)


def _context(relaxed: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if relaxed:
        # Python 3.13+ rejects certificates without a Subject Key Identifier under VERIFY_X509_STRICT.
        # Keep chain and hostname verification; drop only the strict flag.
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


def _wait_turn(host: str, min_interval: float) -> None:
    if min_interval <= 0:
        return
    with _lock:
        wait = _last_call.get(host, 0.0) + min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.monotonic()


def http_get(url: str, *, params: dict | None = None, timeout: int = 40, tries: int = 4,
             min_interval: float = 0.0, relaxed_tls: bool = False, backoff: float = 3.0) -> bytes:
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    return _fetch(url, None, timeout, tries, min_interval, relaxed_tls, backoff)


def http_post_json(url: str, payload: dict, *, timeout: int = 40, tries: int = 4, min_interval: float = 0.0,
                   relaxed_tls: bool = False, backoff: float = 3.0) -> bytes:
    return _fetch(url, json.dumps(payload, ensure_ascii=False).encode(), timeout, tries, min_interval, relaxed_tls,
                  backoff)


def _fetch(url: str, data: bytes | None, timeout: int, tries: int, min_interval: float, relaxed_tls: bool,
           backoff: float) -> bytes:
    host = urllib.parse.urlsplit(url).hostname or ""
    ctx = _context(relaxed_tls or needs_relaxed_tls(host))
    last_error: Exception | None = None
    for attempt in range(tries):
        _wait_turn(host, min_interval)
        try:
            headers = {"User-Agent": UA, "Accept": "application/json, text/html, */*"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_CODES:
                raise
            last_error = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last_error = e
        time.sleep(backoff * (attempt + 1))
    raise RuntimeError(f"{'POST' if data is not None else 'GET'} failed after {tries} tries: {url}") from last_error
