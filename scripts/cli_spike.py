"""CLI spike (design §11, 10/23 items): run the pinned claude -p with a tiny prompt and schema.

  python scripts/cli_spike.py login   # your current interactive login, default config dir
  python scripts/cli_spike.py token   # setup-token from Credential Manager, isolated config dir
  python scripts/cli_spike.py resume  # token mode: a first call, then --resume the same session with a change

Prints one JSON line per case. With --save-fixture, keeps the first successful stream as the parser fixture
(only the fields the parser reads).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.config import load_llm  # noqa: E402
from agent.llm.claude_runner import build_claude_args, build_claude_env, parse_stream_json, preflight  # noqa: E402
from agent.secrets import get_secret  # noqa: E402

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"],
          "additionalProperties": False}
SYSTEM = "你是測試助手。只依照提供的 JSON schema 回答，answer 欄位填「ok」。"
KEEP = {"system": ("type", "subtype", "session_id", "model", "tools", "mcp_servers", "plugins", "apiKeySource"),
        "result": ("type", "subtype", "is_error", "session_id", "structured_output", "usage", "num_turns")}


def run_case(name: str, args: list[str], env: dict, cwd: Path, prompt: str = "請回答。") -> tuple[dict, str]:
    p = subprocess.run(args, input=prompt, capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd,
                       timeout=300)
    events = [json.loads(x) for x in p.stdout.splitlines() if x.strip().startswith("{")]
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    hooks = [e.get("subtype") for e in events if "hook" in str(e.get("subtype", ""))]
    res = parse_stream_json(p.stdout.splitlines())
    return ({"case": name, "exit": p.returncode, "ok": res.ok, "structured": res.structured,
             "error_kind": res.error_kind, "model": res.model, "tools": init.get("tools"),
             "mcp_servers": init.get("mcp_servers"), "plugins": init.get("plugins"),
             "apiKeySource": init.get("apiKeySource"), "hook_events": hooks,
             "stderr": p.stderr.strip()[-300:]}, p.stdout)


def trimmed(stream: str) -> str:
    out = []
    for line in stream.splitlines():
        if not line.strip().startswith("{"):
            continue
        e = json.loads(line)
        if e.get("type") == "system" and e.get("subtype") == "init":
            out.append({k: e[k] for k in KEEP["system"] if k in e})
        elif e.get("type") == "result":
            out.append({k: e[k] for k in KEEP["result"] if k in e})
    return "\n".join(json.dumps(x, ensure_ascii=False) for x in out) + "\n"


def main() -> int:
    mode = sys.argv[1]
    cfg = load_llm()
    work = Path(cfg["work_dir"])
    work.mkdir(parents=True, exist_ok=True)
    print(json.dumps({"preflight": preflight(work)}, ensure_ascii=False))
    tmp = Path(tempfile.mkdtemp())
    sysfile = tmp / "system.md"
    sysfile.write_text(SYSTEM, encoding="utf-8")
    if mode == "login":
        env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        env["DISABLE_UPDATES"] = "1"
    else:
        env = build_claude_env(os.environ, get_secret(cfg["token_secret"]), cfg)
        status = subprocess.run([cfg["exe"], "auth", "status"], capture_output=True, text=True, encoding="utf-8",
                                env=env, cwd=work, timeout=60)
        print(json.dumps({"auth_status": status.stdout.strip()[-400:], "exit": status.returncode}, ensure_ascii=False))
    if mode == "resume":
        first, _ = run_case("first call", build_claude_args(cfg, sysfile, SCHEMA), env, work)
        print(json.dumps(first, ensure_ascii=False))
        session = parse_stream_json(_.splitlines()).session_id
        second, _ = run_case("resume", build_claude_args(cfg, sysfile, SCHEMA, resume_session=session), env, work,
                             prompt="請把 answer 改成 ok2，其餘照舊。")
        print(json.dumps(second | {"session_first": session, "session_second": parse_stream_json(_.splitlines()).session_id},
                         ensure_ascii=False))
        return 0
    saved = False
    cases = [("system-prompt-file + tools empty", cfg | {"system_prompt_flag": "--system-prompt-file"}),
             ("append-system-prompt-file + tools empty", cfg | {"system_prompt_flag": "--append-system-prompt-file"})]
    for name, c in cases:
        result, stream = run_case(name, build_claude_args(c, sysfile, SCHEMA), env, work)
        print(json.dumps(result, ensure_ascii=False))
        if result["ok"] and "--save-fixture" in sys.argv and not saved:
            (ROOT / "tests" / "fixtures" / "claude" / "success.jsonl").write_text(trimmed(stream), encoding="utf-8",
                                                                                  newline="\n")
            saved = True
    return 0


if __name__ == "__main__":
    sys.exit(main())
