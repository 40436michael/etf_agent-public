"""agent_metadata.code_version: which code produced a D-Plan (design §5.7)."""
import hashlib
import subprocess
from pathlib import Path


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=30,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def code_version(repo: Path, diff_out: Path | None = None) -> str:
    """`git:<7>` for a clean checkout; with local changes, `sha256:<12>` over every tracked file's content, and the
    diff saved to `diff_out`. Both fit the schema's ^[A-Za-z0-9_.:/\\-]{1,64}$."""
    try:
        status = _git(repo, "status", "--porcelain", "--untracked-files=no")
        head = _git(repo, "rev-parse", "--short=7", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return "dev-unknown"
    if status.returncode or head.returncode:
        return "dev-unknown"
    if not status.stdout.strip():
        return f"git:{head.stdout.decode().strip()}"
    if diff_out is not None:
        Path(diff_out).write_bytes(_git(repo, "diff", "HEAD").stdout)
    h = hashlib.sha256()
    for name in sorted(_git(repo, "ls-files", "-z").stdout.decode("utf-8").split("\0")):
        p = Path(repo) / name
        if name and p.is_file():
            h.update(name.encode("utf-8") + b"\0" + p.read_bytes() + b"\0")
    return f"sha256:{h.hexdigest()[:12]}"
