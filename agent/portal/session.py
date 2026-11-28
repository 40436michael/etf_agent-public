"""The portal in a persistent Playwright profile: you log in once by hand and scheduled runs reuse that session,
so no password is stored (Plan 2, deviation 1). Reads use the portal's own JSON API from inside the logged-in page;
writes are button clicks (design §5.6)."""
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

from agent import trace

FETCH = """async (path) => {
  const r = await fetch(path, {credentials: 'same-origin', headers: {'Accept': 'application/json'}});
  return {status: r.status, contentType: r.headers.get('content-type') || '', text: await r.text()};
}"""


class SessionExpired(RuntimeError):
    """The portal no longer accepts the saved login; run `python -m agent.portal login`."""


class PortalChanged(RuntimeError):
    """The page no longer looks the way the automation expects; upload by hand and fix the automation."""


@contextmanager
def open_portal(cfg: dict, headless: bool = True) -> Iterator[Page]:
    profile = Path(cfg["profile_dir"])
    profile.mkdir(parents=True, exist_ok=True)
    trace.mark("browser", "starting Playwright")
    with sync_playwright() as p:
        with trace.span("browser launch"):
            context = p.chromium.launch_persistent_context(str(profile), headless=headless, locale="zh-TW",
                                                           timezone_id="Asia/Taipei", accept_downloads=True)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.set_default_timeout(cfg["timeouts"]["navigation_s"] * 1000)
            yield page
        finally:
            context.close()
            trace.mark("browser", "closed")


def api_get(page: Page, path: str) -> dict:
    r = page.evaluate(FETCH, path)
    if r["status"] in (401, 403) or "text/html" in r["contentType"]:
        raise SessionExpired(f"{path}: HTTP {r['status']} ({r['contentType'] or 'no content type'})")
    if r["status"] != 200:
        raise RuntimeError(f"{path}: HTTP {r['status']}")
    return json.loads(r["text"])


def open_docs(page: Page, cfg: dict) -> None:
    """Go to /docs and wait until the portal's own page has turned the saved SSO login into a session: API reads
    made in the first second or two answer 401 (seen 2026-10-24). SessionExpired if it never signs in."""
    page.goto(cfg["base_url"] + "/docs")
    deadline = time.monotonic() + cfg["timeouts"].get("login_s", 20)
    while True:
        try:
            if page.url.startswith(cfg["base_url"]) and page.evaluate(FETCH, "/api/context/")["status"] == 200:
                return
        except PlaywrightError:            # the page may navigate while it signs in
            pass
        if time.monotonic() >= deadline:
            raise SessionExpired("the portal did not sign in with the saved login")
        page.wait_for_timeout(1000)


def login_interactive(cfg: dict, wait_s: int = 600) -> bool:
    """Open a visible browser on the portal and wait until you have logged in (or `wait_s` passes)."""
    with open_portal(cfg, headless=False) as page:
        page.goto(cfg["base_url"])
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if page.url.startswith(cfg["base_url"]):       # the SSO pages live on another host
                try:
                    api_get(page, "/api/context/")
                    page.wait_for_timeout(3000)    # let the browser write the new login to disk before it closes
                    return True
                except (SessionExpired, RuntimeError, PlaywrightError):
                    pass
            page.wait_for_timeout(5000)
    return False
