import docx
import pytest

from agent.config import REPO_ROOT, load_strategy
from agent.llm.claude_runner import ClaudeResult
from agent.strategy_doc.generate import StrategyDoc, check_strategy_doc, generate_strategy_doc
from agent.strategy_doc.render import render_docx

TEMPLATE = REPO_ROOT / "Competition_Guidelines" / "玉山挑戰賽_ETF投資策略說明文件_參賽隊伍繳交格式_v1.docx"


def test_check_rules():
    ok = StrategyDoc("主動AI供應鏈輪動", "以台灣 AI 供應鏈為核心", "理" * 150)
    assert check_strategy_doc(ok) == []
    assert check_strategy_doc(StrategyDoc("AI供應鏈主動", ok.theme, ok.philosophy))       # 不以主動開頭
    assert check_strategy_doc(StrategyDoc("主動AI50", ok.theme, ok.philosophy))           # 有數字
    assert check_strategy_doc(StrategyDoc(ok.name, ok.theme, "短" * 99))                  # 理念不到 100 字
    assert check_strategy_doc(StrategyDoc(ok.name, "題" * 51, ok.philosophy))             # 主題超過 50 字


def test_generate_retries_with_reasons(tmp_path):
    calls = []

    def fake(user_input, system_prompt, schema, **kw):
        calls.append(user_input)
        good = {"name": "主動AI供應鏈輪動", "theme": "AI 供應鏈", "philosophy": "理" * 150}
        bad = dict(good, name="AI 輪動")
        return ClaudeResult(True, bad if len(calls) == 1 else good, "m", "s", 1, 1, None, 0, "")

    d = generate_strategy_doc(load_strategy(), runner=fake, run_dir=tmp_path)
    assert d.name == "主動AI供應鏈輪動" and len(calls) == 2 and "主動" in calls[1]


@pytest.mark.skipif(not TEMPLATE.exists(), reason="官方繳交格式範本不隨 repo 公開，請自行放到 Competition_Guidelines/")
def test_render_docx_roundtrip(tmp_path):
    out = render_docx(StrategyDoc("主動AI供應鏈輪動", "主題", "理" * 150), TEMPLATE, tmp_path / "a.docx")
    t = docx.Document(out).tables[0]
    assert t.cell(0, 1).text == "主動AI供應鏈輪動" and t.cell(2, 1).text == "理" * 150
    assert t.cell(0, 0).text.startswith("ETF 名稱")
