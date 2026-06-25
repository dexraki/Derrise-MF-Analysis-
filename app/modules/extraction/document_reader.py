"""
Converts non-image document formats (CSV, XLSX, DOCX, TXT) to plain text
so Gemini can read them as a text part instead of inline_data.
"""

import os


def read_as_text(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()

    if ext == ".csv" or ext == ".txt":
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    if ext in (".xlsx", ".xls"):
        return _read_excel(file_path)

    if ext in (".docx", ".doc"):
        return _read_word(file_path)

    # Unknown text-ish format — best effort
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _read_excel(file_path: str) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    lines = []
    for sheet in wb.worksheets:
        lines.append(f"[Sheet: {sheet.title}]")
        for row in sheet.iter_rows(values_only=True):
            row_text = "\t".join("" if v is None else str(v) for v in row)
            if row_text.strip():
                lines.append(row_text)
    return "\n".join(lines)


def _read_word(file_path: str) -> str:
    from docx import Document
    doc = Document(file_path)
    lines = [p.text for p in doc.paragraphs if p.text.strip()]
    # Also read tables
    for table in doc.tables:
        for row in table.rows:
            lines.append("\t".join(cell.text.strip() for cell in row.cells))
    return "\n".join(lines)
