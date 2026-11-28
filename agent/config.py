"""Load the YAML config files. Rule numbers live only in config/*.yaml (design §4.1 item 6)."""
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = REPO_ROOT / "config"


def _load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_rules(path: Path | None = None) -> dict:
    return _load_yaml(path or CONFIG_DIR / "rules.yaml")


def load_strategy(path: Path | None = None) -> dict:
    return _load_yaml(path or CONFIG_DIR / "strategy.yaml")


def load_llm(path: Path | None = None) -> dict:
    return _load_yaml(path or CONFIG_DIR / "llm.yaml")


def load_portal(path: Path | None = None) -> dict:
    return _load_yaml(path or CONFIG_DIR / "portal.yaml")


@dataclass(frozen=True)
class Paths:
    data_dir: Path
    runs_dir: Path
    inbox_dir: Path
    outbox_dir: Path
    history_dir: Path
    snapshots_dir: Path
    memory_dir: Path
    work_dir: Path


def load_paths(path: Path | None = None) -> Paths:
    """Resolve the shared data folder layout and create every folder."""
    data = Path(_load_yaml(path or CONFIG_DIR / "paths.yaml")["data_dir"])
    paths = Paths(
        data_dir=data,
        runs_dir=data / "runs",
        inbox_dir=data / "inbox",
        outbox_dir=data / "outbox",
        history_dir=data / "history",
        snapshots_dir=data / "snapshots",
        memory_dir=data / "memory",
        work_dir=data / "work",
    )
    for f in fields(paths):
        getattr(paths, f.name).mkdir(parents=True, exist_ok=True)
    return paths
