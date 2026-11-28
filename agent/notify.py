"""Notifications: always appended to <runs>/notifications.log; a Windows toast when possible; and a Discord message
when a webhook is stored in Windows Credential Manager (python -m agent.secrets set DISCORD_WEBHOOK_URL)."""
import json
import re
import subprocess
import urllib.error
import urllib.request

from agent.config import load_paths
from agent.secrets import get_secret
from agent.timeutil import iso, now_tpe

DISCORD_SECRET = "DISCORD_WEBHOOK_URL"
LEVEL_MARK = {"error": "🚨", "warning": "⚠️", "info": "✅"}

TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$x = $t.GetElementsByTagName('text')
$x.Item(0).AppendChild($t.CreateTextNode($env:ETF_TITLE)) | Out-Null
$x.Item(1).AppendChild($t.CreateTextNode($env:ETF_MESSAGE)) | Out-Null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))
"""


def notify(title: str, message: str, level: str = "info") -> None:
    log = load_paths().runs_dir / "notifications.log"
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{iso(now_tpe())}\t{level}\t{title}\t{message}\n")
    try:
        import os
        env = dict(os.environ, ETF_TITLE=f"[ETF Agent] {title}", ETF_MESSAGE=message[:250])
        subprocess.run(["powershell", "-NoProfile", "-Command", TOAST], env=env, capture_output=True, timeout=20,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))     # no console flash under pythonw
    except Exception:  # the log line is the record; a missing toast must never stop a run
        pass
    url = _discord_url()
    if url:
        try:
            _post_discord(url, discord_payload(title, message, level))
        except Exception as e:     # neither the URL nor the error text: both can carry the webhook's token
            code = f" HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else ""
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"{iso(now_tpe())}\twarning\tDiscord 通知沒有送出\t{type(e).__name__}{code}\n")


def _discord_url() -> str | None:
    """The stored webhook, or None: then only the log and the toast."""
    try:
        url = get_secret(DISCORD_SECRET).strip()
    except Exception:
        return None
    return url.replace("://discordapp.com/", "://discord.com/") or None      # Discord's retired domain


def _escape(text: str) -> str:
    return re.sub(r"([\\*_~`|>])", r"\\\1", text)


def discord_payload(title: str, message: str, level: str) -> dict:
    """Markdown escaped, so file names and paths show as written; no @-mentions and no link previews (flags 4)."""
    content = f"{LEVEL_MARK.get(level, '•')} **{_escape(title)}**\n{_escape(message)}"
    return {"username": "ETF Agent", "content": content[:1900], "allowed_mentions": {"parse": []}, "flags": 4}


def _post_discord(url: str, payload: dict) -> None:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "etf-agent/1.0"})
    with urllib.request.urlopen(req, timeout=10):
        pass
