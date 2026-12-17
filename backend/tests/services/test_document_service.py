import io
import zipfile
import docx
import PyPDF2
import pytest
from fastapi import UploadFile

from backend.services import document_service
from backend.services.document_service import (
    FileTooLargeError,
    extract_text,
    extract_text_from_docx,
    extract_text_from_pdf,
    read_upload_bounded,
)


def _make_pdf_bytes(num_pages: int = 1, password: str | None = None) -> bytes:
    """Create a minimal synthetic PDF with the requested page count."""
    writer = PyPDF2.PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=200, height=200)
    if password is not None:
        writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_text_pdf_bytes(text: str) -> bytes:
    """Create a minimal valid 1-page PDF containing extractable ASCII text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("ascii")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        b"4 0 obj\n<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(out.tell())
        out.write(obj)
    xref_pos = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode("ascii"))
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return out.getvalue()


def _make_docx_bytes(paragraphs: list[str] | None = None) -> bytes:
    """Create a minimal synthetic DOCX containing the given paragraphs."""
    doc = docx.Document()
    for para in paragraphs or ["Jane Doe", "Senior Python Engineer"]:
        doc.add_paragraph(para)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_zip_bytes(entries: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    """Create a synthetic ZIP archive from a mapping of entry names to payloads."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_extract_text_rejects_txt():
    """Test unsupported .txt extension raises ValueError (no UTF-8 fallback)."""
    file_bytes = b"Hello, this is a plain text file."
    with pytest.raises(ValueError, match="Unsupported file format"):
        extract_text(file_bytes, "resume.txt")


def test_extract_text_rejects_unknown_extension():
    """Test unsupported unknown extension raises ValueError."""
    file_bytes = b"\xff\xfe"
    with pytest.raises(ValueError, match="Unsupported file format"):
        extract_text(file_bytes, "resume.unknown")


def test_extract_text_doc_unsupported():
    """Test legacy .doc files raise ValueError."""
    file_bytes = b"dummy"
    with pytest.raises(ValueError, match="legacy binary format is not supported"):
        extract_text(file_bytes, "resume.doc")


@pytest.mark.anyio
async def test_read_upload_bounded_rejects_oversized_and_bad_ext():
    bad_ext = UploadFile(filename="evil.exe", file=io.BytesIO(b"MZ"))
    with pytest.raises(ValueError, match="Unsupported file format"):
        await read_upload_bounded(bad_ext, max_size=1024)

    big_pdf = UploadFile(filename="big.pdf", file=io.BytesIO(b"%PDF-" + b"a" * 2048))
    with pytest.raises(FileTooLargeError):
        await read_upload_bounded(big_pdf, max_size=1024)

    ok_pdf = UploadFile(filename="ok.pdf", file=io.BytesIO(b"%PDF-1.4"))
    data = await read_upload_bounded(ok_pdf, max_size=1024)
    assert data == b"%PDF-1.4"


def test_extract_text_valid_pdf_and_docx():
    """Valid synthetic PDF and DOCX files extract cleanly."""
    pdf_bytes = _make_text_pdf_bytes("Alice Engineer")
    assert "Alice Engineer" in extract_text(pdf_bytes, "resume.pdf")

    docx_bytes = _make_docx_bytes(["Bob Architect", "FastAPI, PostgreSQL"])
    extracted_docx = extract_text(docx_bytes, "resume.docx")
    assert "Bob Architect" in extracted_docx
    assert "FastAPI, PostgreSQL" in extracted_docx


def test_extract_text_rejects_signature_spoofing():
    """Files with mismatched magic bytes for .pdf or .docx are rejected."""
    with pytest.raises(ValueError, match="Invalid PDF file signature"):
        extract_text(b"MZ\x90\x00not-a-pdf", "resume.pdf")

    with pytest.raises(ValueError, match="Invalid DOCX file signature"):
        extract_text(b"%PDF-1.4\nnot-a-docx", "resume.docx")


def test_extract_text_rejects_arbitrary_zip_as_docx():
    """Arbitrary ZIP archives renamed to .docx without OOXML structure are rejected."""
    arbitrary_zip = _make_zip_bytes({"hello.txt": b"not a docx"})
    with pytest.raises(ValueError, match="Invalid DOCX structure"):
        extract_text(arbitrary_zip, "fake.docx")

    partial_zip = _make_zip_bytes({"[Content_Types].xml": b"<Types/>"})
    with pytest.raises(ValueError, match="Invalid DOCX structure"):
        extract_text(partial_zip, "partial.docx")


def test_extract_text_rejects_empty_and_corrupted_files():
    """Empty and corrupted PDF/DOCX payloads return clean ValueError without leaking internals."""
    with pytest.raises(ValueError, match="empty"):
        extract_text(b"", "empty.pdf")
    with pytest.raises(ValueError, match="empty"):
        extract_text(b"", "empty.docx")

    with pytest.raises(ValueError, match="Invalid or corrupted PDF file"):
        extract_text(b"%PDF-1.4\n%%corrupted-payload", "broken.pdf")

    with pytest.raises(ValueError, match="Invalid or corrupted DOCX file"):
        extract_text(b"PK\x03\x04corrupted-zip-payload", "broken.docx")


def test_extract_text_rejects_encrypted_pdf():
    """Encrypted/password-protected PDFs are rejected cleanly."""
    encrypted_pdf = _make_pdf_bytes(num_pages=1, password="secret")
    with pytest.raises(ValueError, match="Encrypted or password-protected PDF"):
        extract_text(encrypted_pdf, "locked.pdf")


def test_extract_text_enforces_pdf_page_limit(monkeypatch):
    """PDFs exceeding MAX_PDF_PAGES are rejected before parsing all pages."""
    monkeypatch.setattr(document_service, "MAX_PDF_PAGES", 3)
    ok_pdf = _make_pdf_bytes(num_pages=3)
    assert extract_text_from_pdf(ok_pdf) == ""

    too_many_pages = _make_pdf_bytes(num_pages=4)
    with pytest.raises(ValueError, match="maximum allowed page count"):
        extract_text_from_pdf(too_many_pages)


def test_extract_text_enforces_docx_archive_bounds(monkeypatch):
    """DOCX archive entry count, uncompressed size, and compression ratio bounds are enforced."""
    base_entries = {
        "[Content_Types].xml": b"<Types/>",
        "word/document.xml": b"<w:document/>",
    }

    # Entry count bound
    monkeypatch.setattr(document_service, "MAX_DOCX_ENTRIES", 2)
    three_entries = _make_zip_bytes({**base_entries, "extra.xml": b"<x/>"})
    with pytest.raises(ValueError, match="maximum allowed entry count"):
        extract_text_from_docx(three_entries)
    monkeypatch.undo()

    # Uncompressed size bound
    monkeypatch.setattr(document_service, "MAX_DOCX_UNCOMPRESSED_BYTES", 256)
    oversized_entry = _make_zip_bytes({**base_entries, "word/styles.xml": b"x" * 300})
    with pytest.raises(ValueError, match="maximum allowed uncompressed size"):
        extract_text_from_docx(oversized_entry)
    monkeypatch.undo()

    # Compression ratio bound (zip-bomb style expansion)
    monkeypatch.setattr(document_service, "MAX_DOCX_COMPRESSION_RATIO", 5)
    high_ratio_zip = _make_zip_bytes(
        {**base_entries, "word/styles.xml": b"A" * 5000},
        compression=zipfile.ZIP_DEFLATED,
    )
    with pytest.raises(ValueError, match="maximum allowed compression ratio"):
        extract_text_from_docx(high_ratio_zip)


def test_extract_text_enforces_max_extracted_text_chars(monkeypatch):
    """Extracted text exceeding MAX_EXTRACTED_TEXT_CHARS is rejected for both PDF and DOCX."""
    monkeypatch.setattr(document_service, "MAX_EXTRACTED_TEXT_CHARS", 15)

    pdf_bytes = _make_text_pdf_bytes("This PDF text is definitely longer than fifteen chars")
    with pytest.raises(ValueError, match="maximum allowed length"):
        extract_text(pdf_bytes, "long.pdf")

    docx_bytes = _make_docx_bytes(["This DOCX text is definitely longer than fifteen chars"])
    with pytest.raises(ValueError, match="maximum allowed length"):
        extract_text(docx_bytes, "long.docx")
