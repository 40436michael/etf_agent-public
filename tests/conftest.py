import pytest

from tests.portal_fake import BASE, FakePortal


@pytest.fixture(scope="session")
def _browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture
def fake_portal_page(_browser):
    context = _browser.new_context(locale="zh-TW")
    fake = FakePortal()
    fake.install(context)
    page = context.new_page()
    page.goto(BASE + "/docs")
    yield page, fake
    context.close()


@pytest.fixture(autouse=True)
def quiet_notifications(monkeypatch):
    """No Windows toasts and no writes to the real notifications log from any test."""
    import agent.run_daily as rd
    sent = []
    monkeypatch.setattr(rd, "notify", lambda title, message, level="info": sent.append((level, title, message)))
    monkeypatch.setattr(rd, "_announced", set())
    return sent


@pytest.fixture(autouse=True)
def no_real_discord(monkeypatch):
    """No test reaches the webhook stored on this PC: notify() finds none."""
    def none_stored(name):
        raise KeyError(name)

    monkeypatch.setattr("agent.notify.get_secret", none_stored)


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Tests never call the real claude: the LLM version runs only where a test passes llm=True and a fake runner."""
    import agent.run_daily as rd
    monkeypatch.setattr(rd, "llm_enabled", lambda trade_date: False)
