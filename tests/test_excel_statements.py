"""Statements saved by the bank as an Excel file."""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

import pytest

from services.imports import ImportService
from services.spreadsheet_statement import OLD_EXCEL, spreadsheet_as_csv

MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def workbook(rows, *, extra=None, date1904=False) -> bytes:
    """Cells are text, numbers, or ("date", serial)."""
    shared: list[str] = []
    lines = []
    for number, row in enumerate(rows, 1):
        cells = []
        for index, value in enumerate(row):
            name = f"{chr(65 + index)}{number}"
            if value is None:
                continue
            if isinstance(value, tuple):
                cells.append(f'<c r="{name}" s="1"><v>{value[1]}</v></c>')
            elif isinstance(value, str):
                shared.append(value)
                cells.append(f'<c r="{name}" t="s"><v>{len(shared) - 1}</v></c>')
            else:
                cells.append(f'<c r="{name}"><v>{value!r}</v></c>')
        lines.append(f'<row r="{number}">{"".join(cells)}</row>')
    files = {
        "xl/workbook.xml": f'<workbook {MAIN} {REL}><workbookPr date1904="{int(date1904)}"/>'
        '<sheets><sheet name="Mov" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/'
        'package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
        "</Relationships>",
        "xl/styles.xml": f'<styleSheet {MAIN}><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/>'
        "</cellXfs></styleSheet>",
        "xl/sharedStrings.xml": f"<sst {MAIN}>"
        + "".join(f"<si><t>{escape(text)}</t></si>" for text in shared)
        + "</sst>",
        "xl/worksheets/sheet1.xml": f'<worksheet {MAIN}><sheetData>{"".join(lines)}'
        "</sheetData></worksheet>",
        **(extra or {}),
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


STATEMENT = [
    ["Extrato de conta", None, None, None],
    ["Titular", "Pessoa de teste", None, None],
    ["Data", "Descrição", "Montante", "Saldo"],
    [("date", 46357), "Café & bolo", -2.35, 1000.0],
    [("date", 46358), "Salário", 1500, 2500.0],
    [("date", 46359.75), "Compra; loja", -12.300000000000001, 2487.7],
]


def test_excel_gives_the_same_rows_as_a_csv(tmp_path):
    path = tmp_path / "extrato.xlsx"
    path.write_bytes(workbook(STATEMENT))
    data = ImportService.read_file(path)
    assert list(data.headers) == ["Data", "Descrição", "Montante", "Saldo"]
    assert [list(row.values())[:3] for row in data.rows] == [
        ["01/12/2026", "Café & bolo", "-2,35"],
        ["02/12/2026", "Salário", "1500"],
        ["03/12/2026", "Compra; loja", "-12,3"],
    ]
    assert len(data.source_sha256) == 64


def test_excel_rows_become_movements(tmp_path):
    path = tmp_path / "extrato.xlsx"
    path.write_bytes(workbook(STATEMENT))
    data = ImportService.read_file(path)
    mapping = ImportService.suggested_mapping(list(data.headers))
    assert (mapping["date"], mapping["amount"]) == ("Data", "Montante")
    assert ImportService.parse_amount(data.rows[0]["Montante"]) == -2.35


def test_mac_workbooks_count_days_from_1904():
    text = spreadsheet_as_csv(workbook([["Data", "Valor"], [("date", 44895), 1]], date1904=True))
    assert "01/12/2026" in text


def test_html_saved_as_xls_is_read(tmp_path):
    path = tmp_path / "movimentos.xls"
    path.write_bytes(
        "<html><meta charset=windows-1252><table><tr><th>Data</th><th>Descrição</th>"
        "<th>Valor</th></tr><tr><td>01/12/2026</td><td>Pão &amp; leite</td><td>-3,20</td>"
        "</tr></table></html>".encode("cp1252")
    )
    data = ImportService.read_file(path)
    assert data.rows == [{"Data": "01/12/2026", "Descrição": "Pão & leite", "Valor": "-3,20"}]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (OLD_EXCEL + b"\x00" * 600, "guarda-o como .xlsx"),
        (b"PK\x03\x04" + b"estragado" * 20, "danificado"),
        (workbook([[None]]), "não tem dados"),
        (
            workbook(
                STATEMENT,
                extra={
                    "xl/sharedStrings.xml": '<!DOCTYPE x [<!ENTITY a "b">]>'
                    f"<sst {MAIN}><si><t>&a;</t></si></sst>"
                },
            ),
            "não é seguro",
        ),
    ],
)
def test_files_that_cannot_be_read_say_why(tmp_path, raw, message):
    path = tmp_path / "x.xls"
    path.write_bytes(raw)
    with pytest.raises(ValueError, match=message):
        ImportService.read_file(path)


def test_a_huge_sheet_is_refused_before_it_fills_the_memory(monkeypatch):
    monkeypatch.setattr("services.spreadsheet_statement.MAX_UNPACKED_BYTES", 200)
    with pytest.raises(ValueError, match="demasiado grande"):
        spreadsheet_as_csv(workbook(STATEMENT))
