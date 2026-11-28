"""Fill the official docx template and convert it to PDF with Word."""
from pathlib import Path

import docx

from agent.strategy_doc.generate import StrategyDoc

MAX_PDF_BYTES = 5 * 1024 * 1024


def render_docx(d: StrategyDoc, template: Path, out_docx: Path) -> Path:
    """The template is one 3×2 table: labels in column 1, content goes into column 2 of the same row."""
    doc = docx.Document(str(template))
    table = doc.tables[0]
    for row, text in enumerate((d.name, d.theme, d.philosophy)):
        table.cell(row, 1).text = text
    out_docx = Path(out_docx)
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_docx))
    return out_docx


def docx_to_pdf(docx_path: Path, pdf_path: Path) -> Path:
    try:
        import win32com.client
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        try:
            document = word.Documents.Open(str(Path(docx_path).resolve()))
            document.SaveAs2(str(Path(pdf_path).resolve()), FileFormat=17)   # 17 = wdFormatPDF
            document.Close(False)
        finally:
            word.Quit()
    except Exception as e:  # Word missing or COM failure
        raise RuntimeError(f"Word could not convert {docx_path}; open it in Word and save as PDF ({e})") from e
    if Path(pdf_path).stat().st_size > MAX_PDF_BYTES:
        raise RuntimeError(f"{pdf_path} is larger than 5 MB")
    return Path(pdf_path)
