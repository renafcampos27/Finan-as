from __future__ import annotations

from datetime import date, timedelta
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from database.engine import FinanceDB
from database.repo import Repo
from services.decision_intelligence import build_decision_briefing
from services.documents import DocumentService
from services.imports import ImportService
from services.pt_invoice_parser import (
    extract_invoice_metadata_from_text,
    extract_pdf_invoice_metadata,
    format_invoice_audit_note,
    parse_at_qr_payload,
    validate_pt_nif,
)
from ui.components.decision_briefing import DecisionBriefingCard
from ui.components.today import SpendTodayCard
from ui.dialogs import TransactionDialog


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# ============================================================================
# F1: Portuguese NIF, AT QR Code (Portaria 195/2020), PDF text & TransactionDialog
# ============================================================================


def test_pt_nif_modulo11_validation() -> None:
    assert validate_pt_nif("503504564") is True  # EDP Comercial
    assert validate_pt_nif("500829993") is True  # Modelo Continente
    assert validate_pt_nif("999999990") is True  # Consumidor final anónimo
    assert validate_pt_nif("503504565") is False  # Bad check digit
    assert validate_pt_nif("012345678") is False  # Invalid prefix 0
    assert validate_pt_nif("12345") is False


def test_parse_at_qr_payload_official_portaria_195_2020() -> None:
    payload = (
        "A:503504564*B:999999990*C:PT*D:FT*E:N*F:20261115*G:FT 2026/0042*"
        "H:CSDF7T5H-42*I1:PT*I7:40.65*I8:9.35*N:9.35*O:50.00*Q:kLp0*R:1234"
    )
    meta = parse_at_qr_payload(payload)
    assert meta is not None
    assert meta.source == "at_qr"
    assert meta.issuer_nif == "503504564"
    assert meta.buyer_nif == ""  # 999999990 anonymous buyer cleared
    assert meta.document_type == "FT"
    assert meta.document_id == "FT 2026/0042"
    assert meta.atcud == "CSDF7T5H-42"
    assert meta.invoice_date == "2026-11-15"
    assert meta.total_amount == pytest.approx(50.00)
    assert meta.vat_amount == pytest.approx(9.35)
    assert meta.fiscal_space == "PT"
    assert meta.hash_signature == "kLp0"
    assert meta.is_credit_note is False
    assert ("23%", 9.35) in meta.vat_breakdown

    # Credit note & Azores fiscal space
    nc_payload = (
        "A:503504564*B:999999990*C:PT*D:NC*E:N*F:20261120*G:NC 2026/0003*"
        "H:AZOR9999-3*I1:PT-AC*I3:10.00*I4:0.40*O:10.40*Q:Ab12"
    )
    nc_meta = parse_at_qr_payload(nc_payload)
    assert nc_meta is not None
    assert nc_meta.is_credit_note is True
    assert nc_meta.vat_amount == pytest.approx(0.40)
    assert ("4%", 0.40) in nc_meta.vat_breakdown

    # Invalid NIF rejected
    assert parse_at_qr_payload("A:503504565*B:999999990*D:FT*O:10.00") is None


def _write_minimal_text_pdf(target: Path, lines: list[str]) -> None:
    """Create a standards-compliant 1-page PDF without external libraries."""
    stream_ops = ["BT", "/F1 12 Tf", "50 780 Td", "18 TL"]
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream_ops.append(f"({escaped}) Tj T*")
    stream_ops.append("ET")
    stream = "\n".join(stream_ops).encode("latin-1", errors="ignore")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream\nendobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    target.write_bytes(bytes(pdf))


def test_extract_pt_invoice_from_real_pdf_and_document_service(
    tmp_path: Path, qapp
) -> None:
    pdf_file = tmp_path / "fatura_001.pdf"
    _write_minimal_text_pdf(
        pdf_file,
        [
            "EDP Comercial - Energia S.A.",
            "NIF: 503504564",
            "ATCUD: JJ88KL22-1049",
            "Data de Emissao: 18/10/2026",
            "Total IVA: 14,12 EUR",
            "Total a Pagar: 84,92 EUR",
        ],
    )

    meta = extract_pdf_invoice_metadata(pdf_file)
    assert meta.has_useful_data is True
    assert meta.supplier == "EDP"
    assert meta.issuer_nif == "503504564"
    assert meta.atcud == "JJ88KL22-1049"
    assert meta.invoice_date == "2026-10-18"
    assert meta.total_amount == pytest.approx(84.92)
    assert meta.vat_amount == pytest.approx(14.12)
    assert meta.suggested_category == "Casa e contas"
    assert "Despesas Gerais" in meta.efatura_bucket
    assert "ATCUD: JJ88KL22-1049" in format_invoice_audit_note(meta)

    # DocumentService.infer_metadata enriches generic filename from PDF content
    supplier, inv_date, total = DocumentService.infer_metadata(pdf_file)
    assert supplier == "EDP"
    assert inv_date == "2026-10-18"
    assert total == pytest.approx(84.92)

    # Health & education e-Fatura classification
    health = extract_invoice_metadata_from_text(
        "Hospital da Luz Lisboa\nNIF: 503504564\nData: 2026-09-05\nTotal a pagar: 65,00 €"
    )
    assert health.suggested_category == "Saúde"
    assert "Saúde" in health.efatura_bucket


def test_transaction_dialog_apply_pt_invoice_preserves_13_labels_and_tab_order(
    tmp_path: Path, qapp
) -> None:
    repo = Repo(FinanceDB(tmp_path / "dlg_pt.sqlite3"))
    dialog = TransactionDialog(repo)
    try:
        # Strict contract lock from test_visual_rendering_windows & test_v332
        assert len(dialog._field_labels) == 13

        qr = (
            "A:503504564*B:999999990*C:PT*D:FT*E:N*F:20261110*G:FT 2026/77*"
            "H:TEST1234-77*I1:PT*N:7.48*O:40.00*Q:xYz9"
        )
        meta = parse_at_qr_payload(qr)
        assert meta is not None
        assert dialog.apply_pt_invoice(meta) is True
        assert dialog.amount.value() == pytest.approx(40.00)
        assert dialog.purchase_date.date().toString("yyyy-MM-dd") == "2026-11-10"
        assert "ATCUD: TEST1234-77" in dialog.notes.toPlainText()
        assert "NIF Emitente: 503504564" in dialog.notes.toPlainText()

        # Verify keyboard accessibility Tab chain (notes -> attach_btn -> Save)
        dialog.details_btn.setChecked(True)
        dialog.show()
        qapp.processEvents()
        dialog.notes.setFocus()
        QTest.keyClick(dialog.notes, Qt.Key_Tab)
        assert dialog.focusWidget() is dialog.attach_btn
        QTest.keyClick(dialog.attach_btn, Qt.Key_Tab)
        save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
        assert dialog.focusWidget() is save
    finally:
        dialog.close()
        dialog.deleteLater()
        repo.db.conn.close()


# ============================================================================
# U5: Safe-to-Spend ("Livre para Gastar") & Unified Review Queue ("Por Rever")
# ============================================================================


def test_decision_briefing_safe_to_spend_and_review_queue_with_privacy(qapp) -> None:
    ref_day = date(2026, 11, 20)  # 11 days left in November (20..30 inclusive)
    briefing = build_decision_briefing(
        totals={"income": 2000.0, "expenses": 900.0, "savings": 1100.0},
        current_balance=1500.0,
        cashflow_forecast={
            "starting_balance": 1500.0,
            "points": [{"date": ref_day.isoformat(), "balance": 1500.0}],
            "events": [
                {"date": (ref_day + timedelta(days=5)).isoformat(), "amount": -350.0},
                {"date": (ref_day + timedelta(days=10)).isoformat(), "amount": -50.0},
                {"date": (ref_day + timedelta(days=45)).isoformat(), "amount": -999.0},
            ],
        },
        subscription_suspects=[{"name": "Spotify", "amount": 10.99}],
        anomalies=[{"key": "a1", "severity": "warning", "amount": 180.0, "date": "2026-11-18"}],
        data_quality={"invalid_dates": 1, "invalid_amounts": 0, "uncategorized": 3},
        as_of=ref_day,
    )
    safe = briefing["safe_to_spend"]
    assert safe["available"] is True
    assert safe["committed_30d"] == pytest.approx(400.0)
    assert safe["amount"] == pytest.approx(1100.0)
    # Without a budget, the money has to last the 30 days of the counted bills.
    assert safe["days_left"] == 30
    assert safe["daily_allowance"] == pytest.approx(36.67)
    assert safe["tone"] == "positive"

    queue = briefing["review_queue"]
    assert queue["total"] == 1 + 1 + 1 + 3
    assert queue["primary_page"] == "movimentos"

    # UI card rendering + privacy masking + click navigation
    card, today = DecisionBriefingCard(), SpendTodayCard()
    emitted: list[tuple[str, str, str]] = []
    card.action_requested.connect(lambda p, c, s: emitted.append((p, c, s)))
    try:
        card.set_data(briefing, privacy=False)
        today.set_data(safe, privacy=False)
        assert today.amount_label.text() == "36,67 €"
        assert "1 100 €" in today.left_label.text()
        assert "Por rever (6)" in card.review_queue_btn.text()
        card.review_queue_btn.click()
        assert emitted == [("movimentos", "", "")]

        today.set_data(safe, privacy=True)
        assert "••••• €" in today.left_label.text()
        assert "1 100" not in today.left_label.text()
    finally:
        card.close()
        card.deleteLater()


# ============================================================================
# F2: Broker CSV Dialects (DEGIRO, XTB, Trading 212, IBKR) & Global Drag&Drop
# ============================================================================


@pytest.mark.parametrize(
    ("headers", "expected_broker"),
    [
        (["Data", "Hora", "Produto", "ISIN", "Descrição", "FX", "Variação", "Saldo", "Ordem ID"], "DEGIRO"),
        (["ID", "Type", "Open time", "Symbol", "Comment", "Profit"], "XTB"),
        (["Action", "Time", "ISIN", "Ticker", "No. of shares", "Price / share", "Result (EUR)", "Withholding tax"], "Trading 212"),
        (["Statement", "Date", "Symbol", "T. Price", "Proceeds", "Comm/Fee", "IBCommission"], "Interactive Brokers (IBKR)"),
    ],
)
def test_broker_dialect_detection_and_mapping(
    headers: list[str], expected_broker: str
) -> None:
    detected = ImportService.detect_bank_dialect(headers)
    assert detected == expected_broker
    assert ImportService.is_broker_dialect(detected) is True
    mapping = ImportService.suggested_mapping(headers)
    assert mapping["date"] != ""
    assert mapping["amount"] != "" or mapping["desc"] != ""


def test_global_drag_and_drop_routes_csv_and_shows_broker_guardrail(
    tmp_path: Path, monkeypatch, qapp
) -> None:
    import database.repo.base as repo_base
    import services.documents as doc_mod
    import utils.app_logging as app_log

    db_file = tmp_path / "f2_dragdrop.sqlite3"
    monkeypatch.setattr(repo_base, "db_path", lambda: db_file)
    monkeypatch.setattr(doc_mod, "attachments_dir", lambda: tmp_path / "anexos")
    monkeypatch.setattr(app_log, "configure_logging", lambda *_a, **_k: None)

    degiro_csv = tmp_path / "degiro_account.csv"
    degiro_csv.write_text(
        "Data,Produto,ISIN,Descrição,FX,Variação,Ordem ID\n"
        "2026-10-15,Vanguard FTSE All-World,IE00BK5BQT80,Dividendo,1.0,24.50,ORD-001\n",
        encoding="utf-8",
    )

    from main import LiquidFinanceApp

    win = LiquidFinanceApp()
    win.repo.set_setting("backup_on_close", "0")
    win.backup_service.run_backup_on_close = lambda silent=True: None
    win.auto_backup_timer.stop()
    try:
        assert win.acceptDrops() is True
        routed = win.handle_dropped_paths([degiro_csv])
        assert routed == "statement"
        import_page = win.pages["importacao"]
        assert import_page.detected_bank == "DEGIRO"
        assert "Extrato de corretora detetado" in import_page.import_status.text()

        # Verify PDF drag-and-drop calls quick_add(invoice_path=...)
        pdf_file = tmp_path / "fatura_edp.pdf"
        pdf_file.write_bytes(b"%PDF-1.4\n%%EOF\n")
        captured: list[Path] = []
        monkeypatch.setattr(
            win,
            "quick_add",
            lambda *, invoice_path=None, qr_payload="": captured.append(invoice_path),
        )
        assert win.handle_dropped_paths([pdf_file]) == "invoice"
        assert captured == [pdf_file]
    finally:
        if "dashboard" in win.pages:
            win.pages["dashboard"].shutdown_workers()
        win.background_task_registry.begin_shutdown()
        win.background_task_registry.wait_for_idle(timeout_ms=5000)
        win.close()
        qapp.processEvents()
        from PySide6.QtCore import QCoreApplication, QEvent

        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            qapp.processEvents()
        win.repo.db.conn.close()
