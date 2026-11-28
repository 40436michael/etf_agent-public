import re
import subprocess

from agent.version import code_version

PATTERN = r"^[A-Za-z0-9_.:/\-]{1,64}$"          # schema: agent_metadata.code_version


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def test_code_version_clean_then_dirty(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", "a.py")
    git(repo, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "init")
    v = code_version(repo)
    assert v.startswith("git:") and len(v) == 11 and re.fullmatch(PATTERN, v)
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    diff = tmp_path / "code.diff"
    v2 = code_version(repo, diff)
    assert v2.startswith("sha256:") and len(v2) == 19 and re.fullmatch(PATTERN, v2)
    assert "x = 2" in diff.read_text(encoding="utf-8")
    (repo / "a.py").write_text("x = 3\n", encoding="utf-8")
    assert code_version(repo) != v2                   # the hash follows the content


def test_code_version_outside_git(tmp_path):
    assert re.fullmatch(PATTERN, code_version(tmp_path))
