import pytest

from agent.portal.session import SessionExpired, api_get


def test_api_get_returns_json(fake_portal_page):
    page, fake = fake_portal_page
    assert api_get(page, "/api/context/")["team"]["name"] == "TEAM_11291"


def test_api_get_raises_session_expired(fake_portal_page):
    page, fake = fake_portal_page
    fake.logged_in = False
    with pytest.raises(SessionExpired):
        api_get(page, "/api/submissions/today/")
