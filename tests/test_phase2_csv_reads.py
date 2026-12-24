"""Single snapshot preview and parser compatibility checks."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest

from services import imports
from services.imports import ImportService


CSV = "Data;Descrição;Valor\r\n31/01/2026;Café;-5,01\r\n"


@pytest.mark.parametrize("reader", [ImportService.read_file, ImportService.read_csv])
def test_one_bounded_read_one_decode_and_exact_fingerprint(reader, monkeypatch):
    payload = CSV.encode("utf-8-sig")
    reads = []
    decodes = []

    class TracedBytes(bytes):
        def decode(self, encoding, errors):
            decodes.append(encoding)
            return super().decode(encoding, errors)

    class TracedFile(BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return TracedBytes(super().read(size))

    monkeypatch.setattr(imports, "MAX_CSV_BYTES", len(payload))
    monkeypatch.setattr(Path, "open", lambda path, mode: TracedFile(payload))
    result = reader(Path("statement.csv"))
    assert reads == [len(payload) + 1]
    assert decodes == ["utf-8-sig"]
    assert result.source_sha256 == sha256(payload).hexdigest()
    assert result.rows[0]["Descrição"] == "Café"


@pytest.mark.parametrize("reader", [ImportService.read_file, ImportService.read_csv])
def test_limit_null_empty_and_file_changes(tmp_path, monkeypatch, reader):
    payload = CSV.encode("utf-8")
    monkeypatch.setattr(imports, "MAX_CSV_BYTES", len(payload))
    path = tmp_path / "test.csv"
    path.write_bytes(payload)
    preview = reader(path)
    path.write_bytes(payload.replace(b"5,01", b"6,01"))
    assert reader(path).source_sha256 != preview.source_sha256
    for data, message in [
        (payload + b"x", "limite"),
        (b"x\0", "nulos"),
        (b"", "vazio"),
    ]:
        path.write_bytes(data)
        with pytest.raises(ValueError, match=message):
            reader(path)


@pytest.mark.parametrize("encoding,word", [("cp1252", "€"), ("iso-8859-1", "\x81")])
def test_csv_encoding_warnings_and_force_csv(tmp_path, encoding, word):
    path = tmp_path / "legacy.qif"
    payload = CSV.replace("Café", word).encode(encoding)
    path.write_bytes(payload)
    forced = ImportService.read_csv(path)
    assert forced.rows[0]["Descrição"] == word
    assert forced.encoding == encoding
    assert forced.warnings
    assert forced.source_sha256 == sha256(payload).hexdigest()
    assert ImportService.read_file(path.rename(tmp_path / "legacy.csv")) == forced


@pytest.mark.parametrize("suffix", ["ofx", "qfx", "qif"])
def test_non_csv_preserves_raw_fingerprint_and_dispatch(tmp_path, suffix):
    path = tmp_path / f"statement.{suffix}"
    content = (
        "!Type:Bank\nD01/31/2026\nT-2.50\nPExample\n^\n"
        if suffix == "qif"
        else "<OFX><STMTTRNRS><BANKTRANLIST><STMTTRN><DTPOSTED>20260131</DTPOSTED>"
        "<TRNAMT>-2.50</TRNAMT><NAME>Example</NAME></STMTTRN></BANKTRANLIST></STMTTRNRS></OFX>"
    )
    payload = content.encode("utf-8-sig")
    path.write_bytes(payload)
    result = ImportService.read_file(path)
    assert len(result.rows) == 1
    assert result.source_sha256 == sha256(payload).hexdigest()
