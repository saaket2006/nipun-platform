import io
import pytest
from fastapi import UploadFile
from backend.services.document_service import extract_text, read_upload_bounded, FileTooLargeError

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
