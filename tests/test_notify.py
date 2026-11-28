import urllib.error
from types import SimpleNamespace

import pytest

import agent.notify as nt

URL = "https://discord.com/api/webhooks/123/secret-token"


@pytest.fixture
def posts(monkeypatch, tmp_path):
    """notify() with its log in tmp_path, no toast, a stored webhook, and Discord posts captured instead of sent."""
    monkeypatch.setattr(nt, "load_paths", lambda: SimpleNamespace(runs_dir=tmp_path))
    monkeypatch.setattr(nt.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(nt, "_discord_url", lambda: URL)
    out = []
    monkeypatch.setattr(nt, "_post_discord", lambda url, payload: out.append((url, payload)))
    return out


def test_notify_also_posts_to_discord(posts, tmp_path):
    nt.notify("已自動送出", "D-Plan_TEAM_11291_2026-10-27.json（llm）")
    (url, payload), = posts
    assert url == URL and payload["allowed_mentions"] == {"parse": []}
    assert "已自動送出" in payload["content"] and "2026-10-27" in payload["content"]
    assert "已自動送出" in (tmp_path / "notifications.log").read_text(encoding="utf-8")


def test_discord_shows_the_level_and_paths_as_written(posts):
    nt.notify("網站登入已過期", r"請手動上傳 C:\etf_agent_data\outbox\D-Plan_TEAM_11291_2026-10-27.json", "error")
    content = posts[0][1]["content"]
    assert content.startswith(nt.LEVEL_MARK["error"])
    assert r"C:\\etf\_agent\_data" in content            # Markdown escaped, so Discord shows the path unchanged


def test_a_failed_post_never_stops_the_run_nor_logs_the_webhook(posts, monkeypatch, tmp_path):
    def down(url, payload):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(nt, "_post_discord", down)
    nt.notify("已自動送出", "x")
    log = (tmp_path / "notifications.log").read_text(encoding="utf-8")
    assert "Discord" in log and "404" in log and "secret-token" not in log and "webhooks" not in log


def test_no_stored_webhook_means_no_post(posts, monkeypatch):
    monkeypatch.setattr(nt, "_discord_url", lambda: None)
    nt.notify("已自動送出", "x")
    assert posts == []


def test_the_webhook_comes_from_credential_manager(monkeypatch):
    stored = {"DISCORD_WEBHOOK_URL": " https://discordapp.com/api/webhooks/1/t \n"}
    monkeypatch.setattr(nt, "get_secret", lambda name: stored[name])
    assert nt._discord_url() == "https://discord.com/api/webhooks/1/t"      # discordapp.com is the retired domain
    stored.clear()
    assert nt._discord_url() is None
