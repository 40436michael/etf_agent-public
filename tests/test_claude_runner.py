import json
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend

from agent import secrets
from agent.config import load_llm
from agent.llm.claude_runner import (build_claude_args, build_claude_env, classify_error, parse_stream_json, preflight,
                                     retryable)

FIX = Path(__file__).parent / "fixtures" / "claude"
CFG = {"exe": "C:/etf_agent_bin/claude-2.1.308.exe", "config_dir": "C:/etf_agent_cfg/claude",
       "work_dir": "C:/etf_agent_data/work", "model": "claude-opus-5-5", "effort": "medium",
       "fallback_model": "claude-sonnet-5-5", "max_turns": 6, "system_prompt_flag": "--system-prompt-file",
       "tools_value": ""}


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


def test_secret_roundtrip():
    prev = keyring.get_keyring()
    keyring.set_keyring(MemoryKeyring())
    try:
        secrets.set_secret("CLAUDE_CODE_OAUTH_TOKEN", "tok")
        assert secrets.get_secret("CLAUDE_CODE_OAUTH_TOKEN") == "tok"
        with pytest.raises(KeyError):
            secrets.get_secret("MISSING")
    finally:
        keyring.set_keyring(prev)


def test_args_have_no_tools_and_schema(tmp_path):
    a = build_claude_args(CFG, tmp_path / "system.md", {"type": "object"})
    assert a[0].endswith("claude-2.1.308.exe") and a[1] == "-p"
    assert a[a.index("--tools") + 1] == "" and a[a.index("--output-format") + 1] == "stream-json"
    assert json.loads(a[a.index("--json-schema") + 1]) == {"type": "object"}
    assert a[a.index("--setting-sources") + 1] == "" and "--strict-mcp-config" in a
    assert a[a.index("--system-prompt-file") + 1] == str(tmp_path / "system.md")


def test_env_strips_api_keys():
    env = build_claude_env({"ANTHROPIC_API_KEY": "x", "ANTHROPIC_AUTH_TOKEN": "y", "PATH": "p"}, "tok", CFG)
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok" and env["DISABLE_UPDATES"] == "1"
    assert env["CLAUDE_CONFIG_DIR"] == CFG["config_dir"] and env["PATH"] == "p"


def test_parse_success_fixture():
    with open(FIX / "success.jsonl", encoding="utf-8") as f:
        r = parse_stream_json(f)
    assert r.ok and isinstance(r.structured, dict) and r.model and r.session_id


def test_parse_rate_limit():
    lines = [json.dumps({"type": "system", "subtype": "api_retry", "error": "rate_limit"}),
             json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True})]
    r = parse_stream_json(lines)
    assert not r.ok and r.error_kind == "rate_limit"


def test_preflight_finds_parent_claude_md(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("x")
    w = tmp_path / "a" / "work"
    w.mkdir(parents=True)
    assert any("CLAUDE.md" in p for p in preflight(w))


def test_resume_adds_the_flag():
    args = build_claude_args(load_llm(), Path("s.md"), {"type": "object"}, resume_session="abc")
    assert args[args.index("--resume") + 1] == "abc" and "--json-schema" in args


def test_quota_errors_are_not_retried():
    res = parse_stream_json([json.dumps({"type": "system", "subtype": "api_retry", "error": "rate_limit"}),
                             json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True})])
    assert classify_error(res) == "quota" and not retryable("quota") and retryable("no_output")


def test_cache_tokens_are_counted():
    res = parse_stream_json((FIX / "success.jsonl").read_text(encoding="utf-8").splitlines())
    assert res.cache_tokens == 932 and res.input_tokens == 2
