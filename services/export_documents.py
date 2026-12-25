"""Pure document builders used by UI export actions.

Keeping HTML generation outside Qt widgets makes the escaping and privacy
rules independently testable and avoids growing the page classes further.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utils.helpers import eur, row_get, safe_float
from utils.output_security import privacy_export_cell


def _on_gui_thread() -> bool:
    """Return True when the caller runs on the Qt application (GUI) thread."""

    from PySide6.QtCore import QCoreApplication, QThread

    app = QCoreApplication.instance()
    if app is None:
        return False
    return QThread.currentThread() is app.thread()


def _render_on_gui_thread(work: Callable[[], Any]) -> Any:
    """BUG-SEC-002: run ``work`` on the GUI thread when needed.

    ``QPrinter`` (and the ``QTextDocument`` that paints through it) has GUI
    thread affinity on Windows: constructing or painting it from a secondary
    QThread crashes or corrupts the print spooler state. Background workers
    (``AsyncTask``/``AsyncPdfExporter``) must therefore marshal the render
    back to the GUI thread via a ``QueuedConnection``.

    When no ``QCoreApplication`` exists (pure headless harness without any Qt
    event machinery) the work runs inline: there is no event loop to dispatch
    to and no concurrent GUI thread to violate.
    """

    from PySide6.QtCore import QCoreApplication

    if QCoreApplication.instance() is None:
        return work()
    if _on_gui_thread():
        return work()

    from PySide6.QtCore import QObject, Qt, Signal

    result: list[Any] = []
    failure: list[BaseException] = []
    finished = threading.Event()

    class _Marshaller(QObject):
        execute = Signal()

        def __init__(self) -> None:
            super().__init__()
            self.execute.connect(
                self._run, Qt.ConnectionType.QueuedConnection
            )

        def _run(self) -> None:
            # Runs on the GUI thread. Qt swallows exceptions raised inside
            # slots, so capture and re-raise them on the waiting thread.
            try:
                result.append(work())
            except BaseException as exc:  # re-raised below on the caller
                failure.append(exc)
            finally:
                finished.set()

    app = QCoreApplication.instance()
    marshaller = _Marshaller()
    # QObject affinity follows the creating thread; the queued connection
    # must execute on the GUI thread, so move the marshaller there first.
    if marshaller.thread() is not app.thread():
        marshaller.moveToThread(app.thread())
    try:
        marshaller.execute.emit()
        if not finished.wait(timeout=60):
            raise RuntimeError(
                "A gera\u00e7\u00e3o do PDF bloqueou: "
                "a thread gr\u00e1fica n\u00e3o processou o pedido."
            )
        if failure:
            raise failure[0]
        return result[0] if result else None
    finally:
        marshaller.deleteLater()


@dataclass(slots=True, frozen=True)
class MovementLine:
    """Text of one row of the movement report, already masked for privacy."""

    date: str
    description: str
    category: str
    account: str
    amount: str
    original: str
    colour: str


def movement_report_lines(
    rows: Iterable[Any], *, privacy: bool = False
) -> list[MovementLine]:
    """Return what the report shows; the painter adds nothing to it."""

    lines: list[MovementLine] = []
    for row in rows:
        amount = safe_float(row_get(row, "amount"))
        split = bool(row_get(row, "split_contribution"))
        lines.append(
            MovementLine(
                date=str(row_get(row, "financial_date") or row_get(row, "date") or ""),
                description=str(
                    privacy_export_cell(row_get(row, "description"), "description", privacy)
                    or ""
                ),
                category=str(
                    privacy_export_cell(
                        row_get(row, "category"), "category", privacy, mask_categories=True
                    )
                    or ""
                ),
                account=str(
                    privacy_export_cell(row_get(row, "account"), "account", privacy) or ""
                ),
                amount=eur(amount, privacy),
                original=f"Original {eur(row_get(row, 'original_amount'), privacy)}"
                if split
                else "",
                colour="#334155" if privacy else "#15803d" if amount >= 0 else "#dc2626",
            )
        )
    return lines


def movement_report_title(count: int, *, privacy: bool = False) -> str:
    return f"Relatório de Movimentos (Total: {'•••' if privacy else count})"


def render_html_to_pdf(html_content: str, output_path: str) -> str:
    """Render HTML content to a PDF file safely.

    Verifies file writability on Windows before invoking Qt printer.
    Returns the resolved output path.
    """
    from PySide6.QtGui import QTextDocument
    from PySide6.QtPrintSupport import QPrinter

    resolved_path = Path(output_path).resolve()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    resolved = str(resolved_path)
    # SEC-EXP-03: Pre-flight check on Windows for file locking/permissions
    # (safe on any thread: plain file I/O has no Qt GUI affinity).
    with open(resolved, "ab"):
        pass

    def _render() -> str:
        # BUG-SEC-002: QPrinter/QTextDocument must be constructed and painted
        # on the GUI thread (Windows print spooler affinity). When invoked
        # from a background worker this whole closure is marshalled there.
        doc = QTextDocument()
        doc.setHtml(html_content)
        printer = QPrinter(QPrinter.HighResolution)
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(resolved)
        doc.print_(printer)
        return resolved

    return str(_render_on_gui_thread(_render))


# Share of the page width: date, description, category, account and amount.
_REPORT_COLUMNS = (
    ("Data", 0.12), ("Descrição", 0.37), ("Categoria", 0.18), ("Conta", 0.17), ("Valor", 0.16),
)


def _paint_movements(path: str, title: str, lines: list[MovementLine]) -> None:
    """Paint the table directly: a rich-text document needs minutes for 30 000 rows."""
    from PySide6.QtCore import QMarginsF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter

    writer = QPdfWriter(path)
    writer.setResolution(150)
    writer.setTitle("Relatório de Movimentos")
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(12, 12, 12, 14), QPageLayout.Unit.Millimeter)
    painter = QPainter()
    if not painter.begin(writer):
        raise OSError(f"Não foi possível escrever o ficheiro {path}.")
    try:
        width, height = float(writer.width()), float(writer.height())
        body, bold, heading = QFont("Segoe UI", 8), QFont("Segoe UI", 8), QFont("Segoe UI", 14)
        bold.setBold(True)
        heading.setBold(True)
        painter.setFont(body)
        metrics = painter.fontMetrics()
        pad, line_height = 7.0, float(metrics.lineSpacing())
        lefts: list[float] = []
        widths = [width * share for _name, share in _REPORT_COLUMNS]
        for index in range(len(widths)):
            lefts.append(sum(widths[:index]))
        ink, border, shade = QColor("#0f172a"), QColor("#dbe3ef"), QColor("#eef4fb")
        whole_words = int(Qt.TextFlag.TextWordWrap)
        anywhere = int(Qt.TextFlag.TextWrapAnywhere)
        left = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        right = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        def wrapping(index: int, text: str) -> int:
            """Break inside a word only when that word alone does not fit."""
            room = widths[index] - 2 * pad
            if metrics.horizontalAdvance(text) <= room:
                return whole_words
            longest = max(text.split(), key=len, default="")
            return whole_words if metrics.horizontalAdvance(longest) <= room else anywhere

        def row(top: float, texts: list[str], row_height: float, colour: QColor, strong: bool) -> None:
            for index, text in enumerate(texts):
                cell = QRectF(lefts[index], top, widths[index], row_height)
                if strong:
                    painter.fillRect(cell, shade)
                painter.setPen(border)
                painter.drawRect(cell)
                last = index == len(texts) - 1
                painter.setPen(colour if last else ink)
                painter.setFont(bold if strong or last else body)
                painter.drawText(
                    cell.adjusted(pad, pad, -pad, -pad), (right if last else left) | wrapping(index, text), text
                )

        def header(top: float) -> float:
            row_height = line_height + 2 * pad
            row(top, [name for name, _share in _REPORT_COLUMNS], row_height, ink, True)
            return top + row_height

        painter.setFont(heading)
        painter.setPen(ink)
        title_height = painter.fontMetrics().height()
        painter.drawText(QRectF(0, 0, width, title_height), left, title)
        page = 1

        def footer() -> None:
            painter.setFont(body)
            painter.setPen(ink)
            painter.drawText(
                QRectF(0, height - line_height, width, line_height), right, f"Página {page}"
            )

        limit = height - line_height - pad
        top = header(title_height + 2 * pad)
        for line in lines:
            amount = line.amount + (f"\n{line.original}" if line.original else "")
            texts = [line.date, line.description, line.category, line.account, amount]
            row_height = line_height * (2 if line.original else 1)
            for index in (1, 2, 3):
                room = widths[index] - 2 * pad
                # Measuring is only needed for the few texts that do not fit.
                if metrics.horizontalAdvance(texts[index]) > room or "\n" in texts[index]:
                    bounds = metrics.boundingRect(
                        0, 0, int(room), 100_000, left | wrapping(index, texts[index]), texts[index]
                    )
                    row_height = max(row_height, float(bounds.height()))
            row_height = min(row_height + 2 * pad, limit - title_height)
            if top + row_height > limit:
                footer()
                writer.newPage()
                page += 1
                top = header(0.0)
            row(top, texts, row_height, QColor(line.colour), False)
            top += row_height
        footer()
    finally:
        painter.end()


def export_movements_to_pdf_file(
    rows: Iterable[Any],
    output_path: str,
    *,
    privacy: bool = False,
) -> str:
    """Write the movement report to a PDF file."""
    lines = movement_report_lines(rows, privacy=privacy)
    title = movement_report_title(len(lines), privacy=privacy)
    resolved_path = Path(output_path).resolve()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    resolved = str(resolved_path)
    # Fails here, with a clear error, when another program holds the file.
    with open(resolved, "ab"):
        pass

    def _render() -> str:
        _paint_movements(resolved, title, lines)
        return resolved

    return str(_render_on_gui_thread(_render))


class AsyncPdfExporter:
    """Encapsulates background PDF generation for execution via AsyncTask or thread workers."""

    def __init__(
        self,
        rows: Iterable[Any],
        output_path: str,
        *,
        privacy: bool = False,
    ) -> None:
        self.rows = list(rows)
        self.output_path = output_path
        self.privacy = privacy
        # BUG-SEC-002 companion: rows are materialised here (GUI thread) and
        # the render itself never touches SQLite, so the AsyncTask worker must
        # not hold the shared connection lock while the render is marshalled
        # back to the GUI thread (that would risk lock-inversion deadlock).
        self.requires_sqlite_lock = False

    def __call__(self) -> str:
        return export_movements_to_pdf_file(
            self.rows,
            self.output_path,
            privacy=self.privacy,
        )
