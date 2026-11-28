"""Raw response snapshots: every fetched body is kept with its URL, content time and hash (design §4.2 ①)."""
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent.timeutil import iso, now_tpe


@dataclass(frozen=True)
class Snapshot:
    key: str              # '<authority>.<endpoint>[.<param>]', e.g. 'twse.t86.20261022'
    url: str
    authority: str
    content_as_of: datetime
    fetched_at: datetime
    sha256: str
    path: Path


def latest_snapshot(store: Path, prefix: str) -> Snapshot | None:
    """The newest indexed snapshot whose key starts with `prefix` (by content time, then fetch time)."""
    index = Path(store) / "index.jsonl"
    if not index.exists():
        return None
    best = None
    for line in index.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        if not d["key"].startswith(prefix):
            continue
        cand = Snapshot(d["key"], d["url"], d["authority"], datetime.fromisoformat(d["content_as_of"]),
                        datetime.fromisoformat(d["fetched_at"]), d["sha256"], Path(store) / d["path"])
        if best is None or (cand.content_as_of, cand.fetched_at) >= (best.content_as_of, best.fetched_at):
            best = cand
    return best


def save_snapshot(store: Path, key: str, url: str, authority: str, content_as_of: datetime, body: bytes) -> Snapshot:
    digest = hashlib.sha256(body).hexdigest()
    folder = Path(store) / content_as_of.strftime("%Y%m%d")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{key}__{digest[:8]}.bin"
    path.write_bytes(body)
    snap = Snapshot(key, url, authority, content_as_of, now_tpe(), digest, path)
    line = {"key": key, "url": url, "authority": authority, "content_as_of": iso(content_as_of),
            "fetched_at": iso(snap.fetched_at), "sha256": digest, "path": str(path.relative_to(store))}
    with open(Path(store) / "index.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return snap
