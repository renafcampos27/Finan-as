"""Portuguese invoice PDF text extractor and official AT QR Code parser.

Implements the official Autoridade Tributária (AT) QR Code payload format
defined by Portaria n.º 195/2020 (fields A..R separated by ``*``), Portuguese
NIF Modulo-11 validation, and native text extraction from PDF invoices using
``pypdf`` (lazy-imported so application startup remains unaffected).

Zero external raster-OCR or C-library dependencies (no OpenCV/pyzbar).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
from typing import Optional

from utils.app_logging import log_warning
from utils.helpers import safe_float

_ANONYMOUS_BUYER_NIF = "999999990"

_VALID_NIF_SINGLE_PREFIXES = frozenset({"1", "2", "3", "5", "6", "8"})
_VALID_NIF_DOUBLE_PREFIXES = frozenset(
    {"45", "70", "71", "72", "74", "75", "77", "78", "79", "90", "91", "98", "99"}
)

_CREDIT_NOTE_DOC_TYPES = frozenset({"NC"})

# Curated Portuguese utility, telecom, retail, health, transport and insurance issuers:
# (pattern, canonical_merchant, suggested_category, efatura_bucket)
_PT_ISSUER_CATALOG: tuple[tuple[re.Pattern[str], str, str, str], ...] = (
    (
        re.compile(r"\bedp\s*(comercial|servi[cç]o|distribui|g[aá]s)?\b", re.IGNORECASE),
        "EDP",
        "Casa e contas",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(endesa|iberdrola|goldenergy|plenitude|galp\s*power|repsol\s*luz)\b", re.IGNORECASE),
        "Energia / Eletricidade",
        "Casa e contas",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(meo|altice|pt\s*comunica)\b", re.IGNORECASE),
        "MEO",
        "Casa e contas",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\bnos\s*(comunica|madeira|a[cç]ores|sgps)?\b", re.IGNORECASE),
        "NOS",
        "Casa e contas",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\bvodafone\b", re.IGNORECASE),
        "Vodafone",
        "Casa e contas",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(nowo|digi\s*portugal|woo|amigo\s*telecom|uzo)\b", re.IGNORECASE),
        "Telecomunicações",
        "Casa e contas",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(epal|[aá]guas\s+d[aeo]|indaqua|smas|simas|emas)\b", re.IGNORECASE),
        "Águas / Saneamento",
        "Casa e contas",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(continente|modelo\s*continente|sonae\s*mc)\b", re.IGNORECASE),
        "Continente",
        "Supermercado",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(pingo\s*doce|jer[oó]nimo\s*martins)\b", re.IGNORECASE),
        "Pingo Doce",
        "Supermercado",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(lidl|aldi|mercadona|auchan|intermarch[eé]|minipre[cç]o)\b", re.IGNORECASE),
        "Supermercado",
        "Supermercado",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(galp|bp\s*portugal|repsol|prio|cepsa)\b", re.IGNORECASE),
        "Combustível",
        "Transporte",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(via\s*verde|brisa|cp\s*-?\s*comboios|carris|metro\s*de\s*lisboa|metro\s*do\s*porto|fertagus|navegante|andante)\b", re.IGNORECASE),
        "Transportes",
        "Transporte",
        "Exigência de Fatura (Passes/IVA)",
    ),
    (
        re.compile(r"\b(farm[aá]cia|cuf|hospital\s+da\s+luz|luz\s+sa[uú]de|lus[ií]adas|trofa\s+sa[uú]de|unilabs|synlab|germano\s+de\s+sousa|wells|cl[ií]nica\s+dent)\b", re.IGNORECASE),
        "Saúde / Farmácia",
        "Saúde",
        "Saúde (15%)",
    ),
    (
        re.compile(r"\b(universidade|instituto\s+polit[eé]cnico|col[eé]gio|creche|escola|propina|forma[cç][aã]o\s+profissional|bertrand|wook|porto\s+editora)\b", re.IGNORECASE),
        "Educação",
        "Educação",
        "Educação (30%)",
    ),
    (
        re.compile(r"\b(restaurante|caf[eé]|pastelaria|padaria|hamburgueria|pizzaria|uber\s*eats|glovo|bolt\s*food|hotel|alojamento)\b", re.IGNORECASE),
        "Restauração",
        "Restaurantes",
        "Exigência de Fatura (15% IVA)",
    ),
    (
        re.compile(r"\b(oficina|norauto|feu\s*vert|midas|repara[cç][aã]o\s+autom[oó]vel|inspe[cç][aã]o\s+peri[oó]dica|cabeleireiro|barbearia|est[eé]tica|gin[aá]sio|fitness\s*hut|solinca|holmes\s*place)\b", re.IGNORECASE),
        "Serviços (IVA Dedutível)",
        "Outros",
        "Exigência de Fatura (15% IVA)",
    ),
    (
        re.compile(r"\b(fidelidade|tranquilidade|generali|allianz|ageas|ok!\s*seguros|logo\s*seguros|zurich|mapfre)\b", re.IGNORECASE),
        "Seguros",
        "Seguros",
        "Despesas Gerais (35%)",
    ),
    (
        re.compile(r"\b(worten|fnac|ikea|leroy\s*merlin|decathlon|amazon|zara|primark)\b", re.IGNORECASE),
        "Compras / Retalho",
        "Compras",
        "Despesas Gerais (35%)",
    ),
)

_AT_QR_EMBEDDED_RE = re.compile(
    r"(A:\d{9}\*B:[^*\r\n]+\*(?:[^\r\n]{12,500}))",
    re.IGNORECASE,
)
_ATCUD_RE = re.compile(
    r"\bATCUD\s*[:#\-]?\s*([A-Z0-9]{1,12}-[0-9]{1,12})\b",
    re.IGNORECASE,
)
_NIF_LABELED_RE = re.compile(
    r"\b(?:NIF|NIPC|N\.?º\s*Contribuinte|Contribuinte|VAT)\s*[:.\-]?\s*(?:PT\s*)?(\d{3}[\s.]?\d{3}[\s.]?\d{3})\b",
    re.IGNORECASE,
)
_TOTAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:total\s+a\s+pagar|valor\s+a\s+pagar|montante\s+a\s+pagar|total\s+fatura|total\s+documento|total\s+c/?\s*iva|total\s+geral)"
        r"[^\d\r\n]{0,28}(?:€|EUR)?\s*(\d{1,3}(?:[.\s]\d{3})*,\d{2}|\d+[.,]\d{2})\s*(?:€|EUR)?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:\btotal\b)[^\d\r\n]{0,18}(?:€|EUR)\s*(\d{1,3}(?:[.\s]\d{3})*,\d{2}|\d+[.,]\d{2})",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:\btotal\b)[^\d\r\n]{0,18}(\d{1,3}(?:[.\s]\d{3})*,\d{2}|\d+[.,]\d{2})\s*(?:€|EUR)",
        re.IGNORECASE,
    ),
)
_VAT_TOTAL_RE = re.compile(
    r"(?:total\s+(?:de\s+)?iva|iva\s+total|imposto\s+total|valor\s+do\s+iva)"
    r"[^\d\r\n]{0,24}(?:€|EUR)?\s*(\d{1,3}(?:[.\s]\d{3})*,\d{2}|\d+[.,]\d{2})",
    re.IGNORECASE,
)
_DATE_LABELED_RE = re.compile(
    r"(?:data\s+(?:de\s+)?emiss[aã]o|data\s+da\s+fatura|data\s+documento|data\s+fatura|emitida\s+em|data\s*:)"
    r"[^\d\r\n]{0,18}"
    r"(?:(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})|(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2}))",
    re.IGNORECASE,
)
_GENERIC_DATE_RE = re.compile(
    r"\b(?:(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})|(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2}))\b"
)


@dataclass(frozen=True, slots=True)
class PTInvoiceMetadata:
    """Structured metadata extracted from a Portuguese invoice or AT QR payload."""

    source: str = ""  # "at_qr", "pdf_text", "filename"
    supplier: str = ""
    issuer_nif: str = ""
    buyer_nif: str = ""
    document_type: str = ""
    document_id: str = ""
    atcud: str = ""
    invoice_date: str = ""  # YYYY-MM-DD
    total_amount: Optional[float] = None
    vat_amount: Optional[float] = None
    fiscal_space: str = ""
    hash_signature: str = ""
    suggested_category: str = ""
    efatura_bucket: str = ""
    is_credit_note: bool = False
    vat_breakdown: tuple[tuple[str, float], ...] = ()

    @property
    def has_useful_data(self) -> bool:
        return bool(
            self.supplier
            or self.issuer_nif
            or self.atcud
            or self.invoice_date
            or self.total_amount is not None
        )


def validate_pt_nif(raw_nif: str) -> bool:
    """Validate a Portuguese 9-digit NIF/NIPC using the official Modulo-11 check."""

    digits = re.sub(r"\D", "", str(raw_nif or ""))
    if len(digits) != 9:
        return False
    if digits == _ANONYMOUS_BUYER_NIF:
        return True
    if (
        digits[0] not in _VALID_NIF_SINGLE_PREFIXES
        and digits[:2] not in _VALID_NIF_DOUBLE_PREFIXES
    ):
        return False
    total = sum(int(digits[idx]) * (9 - idx) for idx in range(8))
    remainder = total % 11
    expected = 0 if remainder in (0, 1) else 11 - remainder
    return int(digits[8]) == expected


def _parse_pt_amount(raw: str) -> Optional[float]:
    cleaned = re.sub(r"[\s€EUR]", "", str(raw or ""), flags=re.IGNORECASE).strip()
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    value = safe_float(cleaned, None)
    if value is None or value < 0:
        return None
    return round(float(value), 2)


def _match_pt_issuer(text: str) -> tuple[str, str, str]:
    """Return (merchant, suggested_category, efatura_bucket) from invoice text."""

    for pattern, canonical, category, bucket in _PT_ISSUER_CATALOG:
        match = pattern.search(text)
        if match:
            found = match.group(0).strip()
            merchant = canonical if len(found) <= 3 else found.title()
            if canonical in {"EDP", "MEO", "NOS", "Vodafone", "Continente", "Pingo Doce"}:
                merchant = canonical
            return merchant, category, bucket
    return "", "", ""


def _parse_yyyymmdd(raw: str) -> str:
    cleaned = re.sub(r"\D", "", str(raw or ""))
    if len(cleaned) != 8:
        return ""
    try:
        return date(int(cleaned[:4]), int(cleaned[4:6]), int(cleaned[6:8])).isoformat()
    except ValueError:
        return ""


def _parse_date_match(match: re.Match[str]) -> str:
    try:
        if match.group(1):
            year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        else:
            day, month, year = int(match.group(4)), int(match.group(5)), int(match.group(6))
        return date(year, month, day).isoformat()
    except (TypeError, ValueError):
        return ""


def parse_at_qr_payload(raw_payload: str) -> Optional[PTInvoiceMetadata]:
    """Parse an official Portuguese AT QR Code payload (Portaria n.º 195/2020).

    Example:
        ``A:503504564*B:999999990*C:PT*D:FT*E:N*F:20261115*G:FT 2026/123*H:ABCD1234-123*I1:PT*I7:40.65*I8:9.35*N:9.35*O:50.00*Q:kLp0*R:1234``
    """

    text = str(raw_payload or "").strip()
    if "*" not in text or ":" not in text:
        return None
    embedded = _AT_QR_EMBEDDED_RE.search(text)
    if embedded:
        text = embedded.group(1).strip()

    fields: dict[str, str] = {}
    for token in text.split("*"):
        token = token.strip()
        if ":" not in token:
            continue
        key, value = token.split(":", 1)
        clean_key = key.strip().upper()
        if clean_key:
            fields[clean_key] = value.strip()

    issuer_nif = re.sub(r"\D", "", fields.get("A", ""))
    if not issuer_nif or not validate_pt_nif(issuer_nif):
        return None
    if not any(k in fields for k in ("D", "F", "G", "H", "O")):
        return None

    buyer_nif = re.sub(r"\D", "", fields.get("B", ""))
    if buyer_nif and not validate_pt_nif(buyer_nif):
        buyer_nif = ""

    doc_type = fields.get("D", "").upper()[:6]
    doc_id = fields.get("G", "")[:80]
    atcud = fields.get("H", "")[:40]
    invoice_date = _parse_yyyymmdd(fields.get("F", ""))
    total_amount = _parse_pt_amount(fields.get("O", ""))
    vat_amount = _parse_pt_amount(fields.get("N", ""))
    fiscal_space = fields.get("I1", "").upper()[:10]
    hash_sig = fields.get("Q", "")[:16]

    rate_labels = (
        ("PT-AC", ("4%", "9%", "16%")),
        ("PT-MA", ("5%", "12%", "22%")),
    )
    reduced_lbl, inter_lbl, normal_lbl = ("6%", "13%", "23%")
    for space_key, labels in rate_labels:
        if fiscal_space == space_key:
            reduced_lbl, inter_lbl, normal_lbl = labels
            break

    breakdown: list[tuple[str, float]] = []
    for prefix in ("I", "J", "K"):
        for idx, lbl in ((4, reduced_lbl), (6, inter_lbl), (8, normal_lbl)):
            val = _parse_pt_amount(fields.get(f"{prefix}{idx}", ""))
            if val is not None and val > 0:
                breakdown.append((lbl, val))

    if vat_amount is None and breakdown:
        vat_amount = round(sum(v for _, v in breakdown), 2)

    supplier_label = f"Fatura NIF {issuer_nif}"
    if doc_id:
        supplier_label = f"{doc_id} (NIF {issuer_nif})"

    return PTInvoiceMetadata(
        source="at_qr",
        supplier=supplier_label[:120],
        issuer_nif=issuer_nif,
        buyer_nif="" if buyer_nif == _ANONYMOUS_BUYER_NIF else buyer_nif,
        document_type=doc_type,
        document_id=doc_id,
        atcud=atcud,
        invoice_date=invoice_date,
        total_amount=total_amount,
        vat_amount=vat_amount,
        fiscal_space=fiscal_space,
        hash_signature=hash_sig,
        suggested_category="",
        efatura_bucket="Despesas Gerais (35%)",
        is_credit_note=doc_type in _CREDIT_NOTE_DOC_TYPES,
        vat_breakdown=tuple(breakdown),
    )


def extract_invoice_metadata_from_text(text: str) -> PTInvoiceMetadata:
    """Extract Portuguese invoice fields from plain text (e.g. PDF text layer)."""

    content = str(text or "")
    if not content.strip():
        return PTInvoiceMetadata()

    qr_meta = parse_at_qr_payload(content)
    merchant, category, bucket = _match_pt_issuer(content)

    if qr_meta is not None:
        return PTInvoiceMetadata(
            source="at_qr",
            supplier=merchant or qr_meta.supplier,
            issuer_nif=qr_meta.issuer_nif,
            buyer_nif=qr_meta.buyer_nif,
            document_type=qr_meta.document_type,
            document_id=qr_meta.document_id,
            atcud=qr_meta.atcud,
            invoice_date=qr_meta.invoice_date,
            total_amount=qr_meta.total_amount,
            vat_amount=qr_meta.vat_amount,
            fiscal_space=qr_meta.fiscal_space,
            hash_signature=qr_meta.hash_signature,
            suggested_category=category or qr_meta.suggested_category,
            efatura_bucket=bucket or qr_meta.efatura_bucket,
            is_credit_note=qr_meta.is_credit_note,
            vat_breakdown=qr_meta.vat_breakdown,
        )

    atcud_match = _ATCUD_RE.search(content)
    atcud = atcud_match.group(1).strip().upper() if atcud_match else ""

    issuer_nif = ""
    buyer_nif = ""
    seen_nifs: list[str] = []
    for nif_match in _NIF_LABELED_RE.finditer(content):
        candidate = re.sub(r"\D", "", nif_match.group(1))
        if candidate == _ANONYMOUS_BUYER_NIF or candidate in seen_nifs:
            continue
        if validate_pt_nif(candidate):
            seen_nifs.append(candidate)
    if seen_nifs:
        issuer_nif = seen_nifs[0]
        if len(seen_nifs) >= 2:
            buyer_nif = seen_nifs[1]

    invoice_date = ""
    labeled_date = _DATE_LABELED_RE.search(content)
    if labeled_date:
        invoice_date = _parse_date_match(labeled_date)
    if not invoice_date:
        for generic_date in _GENERIC_DATE_RE.finditer(content):
            parsed = _parse_date_match(generic_date)
            if parsed:
                invoice_date = parsed
                break

    total_amount: Optional[float] = None
    for total_re in _TOTAL_PATTERNS:
        matches = list(total_re.finditer(content))
        if matches:
            parsed = _parse_pt_amount(matches[-1].group(1))
            if parsed is not None and parsed > 0:
                total_amount = parsed
                break

    vat_amount: Optional[float] = None
    vat_match = _VAT_TOTAL_RE.search(content)
    if vat_match:
        vat_amount = _parse_pt_amount(vat_match.group(1))

    is_credit_note = bool(
        re.search(r"\bnota\s+de\s+cr[eé]dito\b", content, re.IGNORECASE)
    )

    supplier = merchant
    if not supplier and issuer_nif:
        supplier = f"Fatura NIF {issuer_nif}"

    return PTInvoiceMetadata(
        source="pdf_text" if (supplier or issuer_nif or atcud or total_amount is not None) else "",
        supplier=supplier[:120],
        issuer_nif=issuer_nif,
        buyer_nif=buyer_nif,
        document_type="NC" if is_credit_note else ("FT" if atcud else ""),
        atcud=atcud,
        invoice_date=invoice_date,
        total_amount=total_amount,
        vat_amount=vat_amount,
        suggested_category=category,
        efatura_bucket=bucket or ("Despesas Gerais (35%)" if atcud or issuer_nif else ""),
        is_credit_note=is_credit_note,
    )


def _extract_pdf_text_qt(path: Path, max_pages: int) -> str:
    """Extract PDF text using bundled PySide6.QtPdf via in-memory QBuffer (no file lock)."""
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtWidgets import QApplication
    except Exception:
        return ""
    if QApplication.instance() is None:
        return ""
    try:
        raw_bytes = path.read_bytes()
        byte_array = QByteArray(raw_bytes)
        buffer = QBuffer(byte_array)
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            return ""
        doc = QPdfDocument(None)
        try:
            doc.load(buffer)
            page_count = int(doc.pageCount())
            if page_count <= 0:
                return ""
            chunks: list[str] = []
            for idx in range(min(page_count, max(1, int(max_pages)))):
                page_text = doc.getAllText(idx).text() or ""
                if page_text:
                    chunks.append(page_text)
            return "\n".join(chunks)
        finally:
            doc.close()
            buffer.close()
    except Exception as exc:
        log_warning("QtPdf text extraction skipped for %s: %s", path.name, exc)
        return ""


def _extract_pdf_text_pypdf(path: Path, max_pages: int) -> str:
    """Optional pypdf fallback when running headless without a QApplication."""
    try:
        from pypdf import PdfReader
    except Exception:
        return ""
    try:
        reader = PdfReader(str(path), strict=False)
        if getattr(reader, "is_encrypted", False):
            return ""
        chunks: list[str] = []
        for page in list(reader.pages)[: max(1, int(max_pages))]:
            try:
                page_text = page.extract_text() or ""
            except Exception:
                page_text = ""
            if page_text:
                chunks.append(page_text)
        return "\n".join(chunks)
    except Exception as exc:
        log_warning("Ignored unreadable PDF during PT invoice scan %s: %s", path.name, exc)
        return ""


def _extract_pdf_text_raw_fallback(path: Path) -> str:
    """Last-resort extractor for simple uncompressed PDFs when neither QtPdf nor pypdf runs."""
    try:
        raw = path.read_bytes()[: 512 * 1024]
    except OSError:
        return ""
    parts = re.findall(rb"\(([^()\\]{3,200})\)\s*Tj", raw)
    if not parts:
        return ""
    return "\n".join(p.decode("latin-1", errors="ignore") for p in parts[:120])


def extract_pdf_invoice_metadata(
    pdf_path: Path,
    *,
    max_pages: int = 3,
) -> PTInvoiceMetadata:
    """Safely extract Portuguese invoice metadata from a local PDF file."""

    path = Path(pdf_path)
    if not path.is_file() or path.suffix.casefold() != ".pdf":
        return PTInvoiceMetadata()

    combined = _extract_pdf_text_qt(path, max_pages)
    if not combined.strip():
        combined = _extract_pdf_text_pypdf(path, max_pages)
    if not combined.strip():
        combined = _extract_pdf_text_raw_fallback(path)
    if not combined.strip():
        return PTInvoiceMetadata()

    return extract_invoice_metadata_from_text(combined)


def format_invoice_audit_note(meta: PTInvoiceMetadata) -> str:
    """Format concise Portuguese fiscal metadata suitable for transaction notes."""

    parts: list[str] = []
    if meta.atcud:
        parts.append(f"ATCUD: {meta.atcud}")
    if meta.document_id:
        parts.append(f"Doc: {meta.document_id}")
    if meta.issuer_nif:
        parts.append(f"NIF Emitente: {meta.issuer_nif}")
    if meta.vat_amount is not None and meta.vat_amount > 0:
        parts.append(f"IVA: {meta.vat_amount:.2f} €".replace(".", ","))
    if meta.efatura_bucket:
        parts.append(f"e-Fatura: {meta.efatura_bucket}")
    return " · ".join(parts)


__all__ = [
    "PTInvoiceMetadata",
    "extract_invoice_metadata_from_text",
    "extract_pdf_invoice_metadata",
    "format_invoice_audit_note",
    "parse_at_qr_payload",
    "validate_pt_nif",
]
