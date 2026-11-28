"""python -m agent.strategy_doc — generate the strategy document and write the docx and PDF to the outbox."""
import sys

from agent.config import REPO_ROOT, load_paths, load_strategy
from agent.strategy_doc.generate import generate_strategy_doc
from agent.strategy_doc.render import docx_to_pdf, render_docx

TEMPLATE = REPO_ROOT / "Competition_Guidelines" / "玉山挑戰賽_ETF投資策略說明文件_參賽隊伍繳交格式_v1.docx"


def main() -> int:
    paths = load_paths()
    d = generate_strategy_doc(load_strategy())
    print(f"名稱：{d.name}\n主題：{d.theme}\n理念（{len(d.philosophy)} 字）：{d.philosophy}")
    out = render_docx(d, TEMPLATE, paths.outbox_dir / "策略說明文件_TEAM_11291.docx")
    pdf = docx_to_pdf(out, out.with_suffix(".pdf"))
    print(f"docx: {out}\npdf: {pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
