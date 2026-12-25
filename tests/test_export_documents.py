from __future__ import annotations

from pathlib import Path

import pytest

from services.export_documents import (
    export_movements_to_pdf_file,
    movement_report_lines,
    movement_report_title,
)
from utils.helpers import eur


@pytest.fixture
def qapp():
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    # The offscreen platform has no fonts, and without them a PDF has no text.
    if "Segoe UI" not in QFontDatabase.families():
        for name in ("segoeui.ttf", "segoeuib.ttf"):
            if QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{name}") < 0:
                pytest.skip("Sem tipos de letra para escrever o PDF.")
    return app


def _pdf_pages(path: Path) -> list[str]:
    from PySide6.QtCore import QEventLoop
    from PySide6.QtPdf import QPdfDocument

    document = QPdfDocument()
    document.load(str(path))
    QEventLoop().processEvents()
    # Qt can report a page letter by letter, so only the letters are compared.
    pages = [
        "".join(document.getAllText(index).text().split())
        for index in range(document.pageCount())
    ]
    document.close()
    return pages


def _rows(count: int) -> list[dict]:
    return [
        {"date": "2026-07-25", "description": f"Compra {index}", "category": "Lazer",
         "account": "Conta", "amount": -12.5}
        for index in range(count)
    ]


def test_movement_pdf_shows_user_content_literally(qapp, tmp_path) -> None:
    path = tmp_path / "movimentos.pdf"
    text = "<script>alert('x')</script> & café"
    export_movements_to_pdf_file(
        [{"date": "2026-07-25", "description": text, "category": "Casa < manutenção",
          "account": 'Conta "principal"', "amount": -12.5}],
        str(path),
    )
    page = "".join(_pdf_pages(path)[0].split())
    for expected in (text, "Casa < manutenção", 'Conta "principal"', "2026-07-25", "-12,50 €"):
        assert "".join(expected.split()).replace("-", "") in page.replace("-", "").replace("−", "")


def test_movement_pdf_has_every_row_and_repeats_the_header(qapp, tmp_path) -> None:
    path = tmp_path / "movimentos.pdf"
    export_movements_to_pdf_file(_rows(150), str(path))
    pages = _pdf_pages(path)
    assert len(pages) > 1
    assert all("Descrição" in page for page in pages)
    text = "\n".join(pages)
    assert [index for index in range(150) if f"Compra{index}Lazer" not in text] == []


def test_long_description_is_not_cut(qapp, tmp_path) -> None:
    path = tmp_path / "movimentos.pdf"
    words = [f"palavra{index}" for index in range(60)]
    export_movements_to_pdf_file(
        [{"date": "2026-07-25", "description": " ".join(words), "amount": -1}], str(path)
    )
    text = "".join("".join(_pdf_pages(path)).split())
    assert all(word in text for word in words)


def test_movement_pdf_respects_privacy_mode() -> None:
    line = movement_report_lines(
        [{"date": "2026-07-25", "description": "Teste", "amount": -1234.56}],
        privacy=True,
    )[0]
    assert line.amount == eur(-1234.56, True)
    assert "Teste" not in line.description
    assert line.colour == "#334155"
    assert movement_report_title(7, privacy=True).endswith("(Total: •••)")
