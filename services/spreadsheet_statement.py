"""Read the first table of an Excel statement (.xlsx) as plain text cells.

An .xlsx is a zip with XML inside, so no extra library is needed. Banks also
save HTML or tab-separated text under the name .xls, which is read here too;
the old binary .xls is not, and the message says what to do instead.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import datetime, timedelta
from html.parser import HTMLParser
from xml.etree import ElementTree

MAX_UNPACKED_BYTES = 128 * 1024 * 1024
MAX_ROWS = 500_000
MAX_COLUMNS = 256
_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_DATE_FORMATS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47}
OLD_EXCEL = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def is_spreadsheet(raw: bytes) -> bool:
    return raw.startswith((b"PK\x03\x04", OLD_EXCEL)) or _looks_like_html(raw)


def spreadsheet_as_csv(raw: bytes) -> str:
    """The table as semicolon-separated text; the rest of the import is shared."""
    if raw.startswith(OLD_EXCEL):
        raise ValueError(
            "Este ficheiro é do Excel antigo (.xls). Abre-o no Excel e guarda-o "
            "como .xlsx ou CSV para o importares."
        )
    rows = _html_rows(raw) if _looks_like_html(raw) else _xlsx_rows(raw)
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        raise ValueError("O ficheiro Excel não tem dados na primeira folha.")
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerows(rows)
    return output.getvalue()


# -- .xlsx ------------------------------------------------------------------


def _member(archive: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_UNPACKED_BYTES:
        raise ValueError("O ficheiro Excel é demasiado grande para ser lido.")
    with archive.open(info) as stream:
        # The declared size can lie; what is read cannot.
        content = stream.read(MAX_UNPACKED_BYTES + 1)
    if len(content) > MAX_UNPACKED_BYTES:
        raise ValueError("O ficheiro Excel é demasiado grande para ser lido.")
    if b"<!DOCTYPE" in content[:2048] or b"<!ENTITY" in content:
        raise ValueError("O ficheiro Excel tem conteúdo que não é seguro abrir.")
    return content


def _xlsx_rows(raw: bytes) -> list[list[str]]:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            workbook = _member(archive, "xl/workbook.xml")
            if workbook is None:
                raise ValueError("O ficheiro não é um Excel válido.")
            book = ElementTree.fromstring(workbook)
            properties = book.find(f"{_MAIN}workbookPr")
            since_1904 = properties is not None and properties.get("date1904") in {"1", "true"}
            shared = _shared_strings(_member(archive, "xl/sharedStrings.xml"))
            dates = _date_styles(_member(archive, "xl/styles.xml"))
            best: list[list[str]] = []
            for path in _sheet_paths(book, _member(archive, "xl/_rels/workbook.xml.rels")):
                content = _member(archive, path)
                if content is None:
                    continue
                rows = _sheet_rows(content, shared, dates, since_1904)
                if any(any(row) for row in rows):
                    best = rows
                    break  # The first sheet with data is the statement.
            return best
    except (zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, OSError) as exc:
        raise ValueError("O ficheiro Excel está danificado ou protegido.") from exc


def _sheet_paths(book: ElementTree.Element, relations: bytes | None) -> list[str]:
    targets: dict[str, str] = {}
    if relations is not None:
        for relation in ElementTree.fromstring(relations):
            target = str(relation.get("Target") or "")
            targets[str(relation.get("Id") or "")] = (
                target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            )
    paths = [
        targets.get(str(sheet.get(f"{_REL}id") or ""), "")
        for sheet in book.iter(f"{_MAIN}sheet")
        if sheet.get("state", "visible") == "visible"
    ]
    return [path for path in paths if path] or ["xl/worksheets/sheet1.xml"]


def _shared_strings(content: bytes | None) -> list[str]:
    if content is None:
        return []
    return [
        # Phonetic hints (rPh) are not part of the text.
        "".join(
            text.text or ""
            for part in [item, *item.findall(f"{_MAIN}r")]
            for text in part.findall(f"{_MAIN}t")
        )
        for item in ElementTree.fromstring(content).findall(f"{_MAIN}si")
    ]


def _date_styles(content: bytes | None) -> set[int]:
    if content is None:
        return set()
    root = ElementTree.fromstring(content)
    custom = {
        int(item.get("numFmtId") or 0): str(item.get("formatCode") or "")
        for item in root.iter(f"{_MAIN}numFmt")
    }

    def is_date(number_format: int) -> bool:
        if number_format in _DATE_FORMATS:
            return True
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", custom.get(number_format, ""))
        return bool(re.search(r"[dy]", code, re.IGNORECASE))

    formats = root.find(f"{_MAIN}cellXfs")
    return {
        index
        for index, style in enumerate(formats if formats is not None else ())
        if is_date(int(style.get("numFmtId") or 0))
    }


def _column(reference: str, fallback: int) -> int:
    letters = re.match(r"[A-Z]+", reference or "")
    if letters is None:
        return fallback
    number = 0
    for letter in letters.group():
        number = number * 26 + ord(letter) - 64
    return number - 1


def _sheet_rows(
    content: bytes, shared: list[str], dates: set[int], since_1904: bool
) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in ElementTree.fromstring(content).iter(f"{_MAIN}row"):
        if len(rows) >= MAX_ROWS:
            raise ValueError(f"O ficheiro Excel tem mais de {MAX_ROWS} linhas.")
        cells: list[str] = []
        for cell in row.findall(f"{_MAIN}c"):
            column = _column(str(cell.get("r") or ""), len(cells))
            if column >= MAX_COLUMNS:
                continue
            cells.extend([""] * (column + 1 - len(cells)))
            cells[column] = _cell_text(cell, shared, dates, since_1904)
        rows.append(cells)
    width = max((len(row) for row in rows), default=0)
    # Columns that are empty in every row are only spacing.
    padded = [row + [""] * (width - len(row)) for row in rows]
    used = [i for i in range(width) if any(row[i].strip() for row in padded)]
    return [[row[i] for i in used] for row in padded]


def _cell_text(
    cell: ElementTree.Element, shared: list[str], dates: set[int], since_1904: bool
) -> str:
    kind = str(cell.get("t") or "n")
    if kind == "inlineStr":
        return "".join(text.text or "" for text in cell.iter(f"{_MAIN}t")).strip()
    value = cell.find(f"{_MAIN}v")
    raw = str(value.text or "") if value is not None else ""
    if not raw or kind == "e":
        return ""
    if kind == "s":
        index = int(raw)
        return shared[index].strip() if 0 <= index < len(shared) else ""
    if kind in {"str", "b"}:
        return raw.strip()
    if kind == "d":
        return raw[:10]
    try:
        number = float(raw)
    except ValueError:
        return raw.strip()
    if int(cell.get("s") or 0) in dates:
        return _date_text(number, since_1904)
    # 15 digits is what Excel itself keeps: 12.3 is stored as 12.300000000000001.
    text = f"{number:.15g}"
    if "e" in text:
        text = f"{number:.2f}"
    return text.replace(".", ",")


def _date_text(serial: float, since_1904: bool) -> str:
    if not 0 < serial < 2_958_466:
        return ""
    start = datetime(1904, 1, 1) if since_1904 else datetime(1899, 12, 30)
    return (start + timedelta(days=int(serial))).strftime("%d/%m/%Y")


# -- HTML saved as .xls --------------------------------------------------------


def _looks_like_html(raw: bytes) -> bool:
    head = raw[:4096].replace(b"\x00", b"").lower()
    return b"<table" in head or b"<html" in head


class _Tables(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
        elif tag in {"td", "th"} and self.rows:
            self._cell = []
            self.rows[-1].append("")
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell is not None:
            self.rows[-1][-1] = " ".join("".join(self._cell).split())
            self._cell = None


def _html_rows(raw: bytes) -> list[list[str]]:
    declared = re.search(rb"charset=[\"']?([\w-]+)", raw[:4096], re.IGNORECASE)
    encodings = [declared.group(1).decode("ascii")] if declared else []
    for encoding in (*encodings, "utf-8-sig", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except (LookupError, UnicodeDecodeError):
            continue
    else:
        text = raw.decode("cp1252", errors="replace")
    parser = _Tables()
    parser.feed(text)
    if len(parser.rows) > MAX_ROWS:
        raise ValueError(f"O ficheiro tem mais de {MAX_ROWS} linhas.")
    return parser.rows


__all__ = ["is_spreadsheet", "spreadsheet_as_csv"]
