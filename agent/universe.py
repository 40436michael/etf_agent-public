"""The contest's 150-stock universe (data/universe.csv)."""
import csv
from dataclasses import dataclass
from pathlib import Path

from agent.config import REPO_ROOT


@dataclass(frozen=True)
class StockInfo:
    code: str
    name: str
    market: str          # 'twse' or 'tpex'
    list_rank: int       # order within its market in the official list
    sector: str
    sub_industry: str
    ai_exposure: str     # '核心' | '相關' | '無'
    theme_group: str

    @property
    def is_ai(self) -> bool:
        return self.ai_exposure in ("核心", "相關")


def load_universe(path: Path | None = None) -> dict[str, StockInfo]:
    path = path or REPO_ROOT / "data" / "universe.csv"
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {
            r["code"]: StockInfo(
                code=r["code"],
                name=r["name"],
                market=r["market"],
                list_rank=int(r["list_rank"]),
                sector=r["sector"],
                sub_industry=r["sub_industry"],
                ai_exposure=r["ai_exposure"],
                theme_group=r["theme_group"],
            )
            for r in csv.DictReader(f)
        }
