"""Generate the three strategy-document fields with `claude -p` (design §5.9). The text is the Agent's own."""
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent.config import REPO_ROOT, load_paths
from agent.llm.claude_runner import run_structured

PROMPT = REPO_ROOT / "agent_runtime" / "prompts" / "strategy_doc.md"
NAME_CHARS = re.compile(r"[一-鿿A-Za-z]+")
SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "maxLength": 20},
        "theme": {"type": "string", "maxLength": 50},
        "philosophy": {"type": "string", "minLength": 100, "maxLength": 300},
    },
    "required": ["name", "theme", "philosophy"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class StrategyDoc:
    name: str
    theme: str
    philosophy: str


def check_strategy_doc(d: StrategyDoc) -> list[str]:
    """The template's limits: name ≤20 chars, starts with 主動, Chinese or English letters only."""
    problems = []
    if len(d.name) > 20:
        problems.append(f"名稱 {len(d.name)} 字，超過 20 字")
    if not d.name.startswith("主動"):
        problems.append("名稱必須以「主動」開頭")
    if not NAME_CHARS.fullmatch(d.name):
        problems.append("名稱只能用中文字或英文字母，不能有數字、空格或符號")
    if not d.theme or len(d.theme) > 50:
        problems.append(f"投資主題 {len(d.theme)} 字，需要 1–50 字")
    if not 100 <= len(d.philosophy) <= 300:
        problems.append(f"投資理念 {len(d.philosophy)} 字，需要 100–300 字")
    return problems


def _brief(strategy: dict) -> str:
    regimes = "、".join({"risk_on": "偏多", "neutral": "中性", "risk_off": "偏空"}[r] for r in strategy["regimes"])
    return ("請依系統提示寫出三個欄位。目前的策略設定（只供理解，不要把數字寫進文件）：\n"
            f"- 盤勢分級：{regimes}，依盤勢切換因子權重與風險水位。\n"
            "- 因子：月營收（成長、加速、未預期營收、創新高）、投信與外資籌碼、中期價格動能（偏空時不用）、催化劑。\n"
            "- 風控：依波動度配置、族群與高 beta 群上限、防守池下限、流動性門檻、Active Share 檢查。\n")


def generate_strategy_doc(strategy: dict, runner: Callable = run_structured, tries: int = 3,
                          run_dir: Path | None = None) -> StrategyDoc:
    system_prompt = PROMPT.read_text(encoding="utf-8")
    run_dir = run_dir or load_paths().runs_dir / "strategy_doc"
    user_input = _brief(strategy)
    for attempt in range(1, tries + 1):
        res = runner(user_input, system_prompt, SCHEMA, run_dir=Path(run_dir) / f"attempt{attempt}")
        if not res.ok:
            raise RuntimeError(f"claude -p failed: {res.error_kind} {res.stderr}")
        d = StrategyDoc(**{k: str(res.structured[k]).strip() for k in ("name", "theme", "philosophy")})
        problems = check_strategy_doc(d)
        if not problems:
            return d
        user_input = _brief(strategy) + "\n上一次的結果沒有通過檢查，請修正：\n" + "\n".join(f"- {p}" for p in problems)
    raise RuntimeError(f"strategy document failed the checks after {tries} tries: {problems}")
