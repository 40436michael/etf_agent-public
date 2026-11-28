"""Run the pinned `claude -p` with no tools and a JSON schema; parse its stream-json (design §5.3).

Plan 2 adds `--resume <session>` (gate feedback to the same session), error classes and transcript copies.
"""
import json
import os
import shutil
import signal
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from agent import trace
from agent.config import load_llm
from agent.secrets import get_secret

STRIPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
RETRY_CATEGORY_FIELDS = ("error", "error_type", "category")


@dataclass(frozen=True)
class ClaudeResult:
    ok: bool
    structured: dict | None
    model: str | None
    session_id: str | None
    input_tokens: int | None
    output_tokens: int | None
    error_kind: str | None
    exit_code: int | None
    stderr: str
    cache_tokens: int | None = None       # cache_creation + cache_read input tokens


NOT_RETRYABLE = ("quota", "billing", "auth")


def classify_error(res: ClaudeResult) -> str:
    """quota, billing, auth (never retried, never sent to --fallback-model), timeout, no_output or other."""
    if res.ok:
        return "ok"
    kind, text = (res.error_kind or "").lower(), (res.stderr or "").lower()
    if "rate_limit" in kind or any(w in text for w in ("rate limit", "usage limit", "limit reached")):
        return "quota"
    if "billing" in kind or "billing" in text:
        return "billing"
    if "auth" in kind or kind == "no_token" or "authentication" in text:
        return "auth"
    if kind == "timeout":
        return "timeout"
    if kind in ("success", "no_result", "error_max_turns"):
        return "no_output"
    return "other"


def retryable(kind: str) -> bool:
    return kind not in NOT_RETRYABLE


def build_claude_args(cfg: dict, system_prompt_file: Path, schema: dict, resume_session: str | None = None) -> list[str]:
    args = [str(cfg["exe"]), "-p",
            "--model", cfg["model"], "--effort", cfg["effort"],
            cfg["system_prompt_flag"], str(system_prompt_file),
            "--tools", cfg["tools_value"],
            "--output-format", "stream-json", "--verbose",
            "--json-schema", json.dumps(schema, ensure_ascii=False),
            "--setting-sources", "", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--permission-prompts", "none",
            "--max-turns", str(cfg["max_turns"])]
    if cfg.get("fallback_model"):
        args += ["--fallback-model", cfg["fallback_model"]]
    if resume_session:
        args += ["--resume", resume_session]
    return args


def build_claude_env(base: Mapping[str, str], token: str, cfg: dict) -> dict[str, str]:
    env = {k: v for k, v in base.items() if k not in STRIPPED_ENV}
    env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    env["CLAUDE_CONFIG_DIR"] = str(cfg["config_dir"])
    env["DISABLE_UPDATES"] = "1"
    return env


def parse_stream_json(lines: Iterable[str]) -> ClaudeResult:
    model = session = None
    retry_kind = None
    result = None
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            model, session = ev.get("model"), ev.get("session_id")
        elif ev.get("type") == "system" and ev.get("subtype") == "api_retry":
            retry_kind = next((str(ev[k]) for k in RETRY_CATEGORY_FIELDS if ev.get(k)), "unknown")
        elif ev.get("type") == "result":
            result = ev
    if result is None:
        return ClaudeResult(False, None, model, session, None, None, retry_kind or "no_result", None, "")
    usage = result.get("usage") or {}
    structured = result.get("structured_output")
    ok = result.get("subtype") == "success" and not result.get("is_error") and isinstance(structured, dict)
    kind = None if ok else (retry_kind or result.get("subtype") or "error")
    cache = None
    if "cache_creation_input_tokens" in usage or "cache_read_input_tokens" in usage:
        cache = (usage.get("cache_creation_input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0)
    return ClaudeResult(ok, structured if ok else None, model, result.get("session_id") or session,
                        usage.get("input_tokens"), usage.get("output_tokens"), kind, None, "", cache)


def preflight(work_dir: Path) -> list[str]:
    """CLAUDE.md or .claude/ in the work dir or any parent would leak into `claude -p` (§5.3)."""
    problems = []
    for d in [Path(work_dir), *Path(work_dir).parents]:
        for name in ("CLAUDE.md", ".claude"):
            if (d / name).exists():
                problems.append(str(d / name))
    return problems


def _copy_transcript(cfg: dict, session_id: str | None, run_dir: Path) -> None:
    if not session_id:
        return
    found = sorted((Path(cfg["config_dir"]) / "projects").rglob(f"{session_id}.jsonl"))
    if found:
        shutil.copy2(found[-1], run_dir / "transcript.jsonl")


def run_structured(user_input: str, system_prompt: str, schema: dict, *, run_dir: Path,
                   cfg: dict | None = None, timeout_s: int | None = None,
                   resume_session: str | None = None) -> ClaudeResult:
    cfg = cfg or load_llm()
    work_dir = Path(cfg["work_dir"])
    work_dir.mkdir(parents=True, exist_ok=True)
    problems = preflight(work_dir)
    if problems:
        return ClaudeResult(False, None, None, None, None, None, "preflight", None, "; ".join(problems))
    try:
        token = get_secret(cfg["token_secret"])
    except KeyError as e:
        return ClaudeResult(False, None, None, None, None, None, "no_token", None, str(e))
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    system_file = run_dir / "system.md"
    system_file.write_text(system_prompt, encoding="utf-8")
    proc = subprocess.Popen(build_claude_args(cfg, system_file, schema, resume_session), cwd=work_dir,
                            env=build_claude_env(os.environ, token, cfg), stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    timed_out = False
    try:
        with trace.span("claude"):
            out, err = proc.communicate(user_input, timeout=timeout_s or cfg["timeouts"]["prelim"])
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.send_signal(signal.CTRL_BREAK_EVENT)      # let Claude finish the turn cleanly first
        try:
            out, err = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
    (run_dir / "stream.jsonl").write_text(out or "", encoding="utf-8")
    res = parse_stream_json((out or "").splitlines())
    try:
        _copy_transcript(cfg, res.session_id, run_dir)
    except OSError:
        pass                                   # the stream already holds the run; the transcript is a convenience
    ok = res.ok and proc.returncode == 0 and not timed_out
    kind = "timeout" if timed_out else (res.error_kind if not ok and res.error_kind else (None if ok else "exit_code"))
    return replace(res, ok=ok, structured=res.structured if ok else None, error_kind=kind,
                   exit_code=proc.returncode, stderr=(err or "")[-4000:])
