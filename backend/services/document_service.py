import io
import os
from typing import Optional, Set
import PyPDF2
import docx
import logging

from backend.config import settings

logger = logging.getLogger("resume_screener")


class FileTooLargeError(ValueError):
    """Raised when an uploaded file exceeds the configured maximum byte limit."""


async def read_upload_bounded(
    upload_file,
    max_size: Optional[int] = None,
    allowed_extensions: Optional[Set[str]] = None,
) -> bytes:
    """Validate upload file extension before reading and enforce a bounded byte limit."""
    if max_size is None:
        max_size = settings.MAX_FILE_SIZE
    if allowed_extensions is None:
        allowed_extensions = settings.ALLOWED_EXTENSIONS

    filename = (getattr(upload_file, "filename", None) or "").strip()
    _, ext = os.path.splitext(filename.lower())
    if not filename or ext not in allowed_extensions:
        allowed_list = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"Unsupported file format '{ext or 'unknown'}'. Allowed formats: {allowed_list}.")

    chunks = []
    total_read = 0
    chunk_size = 64 * 1024  # 64 KiB
    limit = max_size + 1

    while total_read < limit:
        to_read = min(chunk_size, limit - total_read)
        chunk = await upload_file.read(to_read)
        if not chunk:
            break
        chunks.append(chunk)
        total_read += len(chunk)
        if total_read > max_size:
            raise FileTooLargeError(
                f"File '{filename}' exceeds the maximum allowed size of {max_size // (1024 * 1024)}MB."
            )

    return b"".join(chunks)

def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract text from a PDF file."""
    text = ""
    try:
        reader = PyPDF2.PdfReader(io.BytesIO(file_bytes))
        for page in reader.pages:
            extracted = page.extract_text()
            if extracted:
                text += extracted + "\n"
    except Exception as e:
        logger.error("Failed to read PDF: %s", e)
        raise ValueError(f"Failed to read PDF file format: {e}")
    logger.debug("Successfully extracted %d characters from PDF", len(text))
    return text.strip()

def extract_text_from_docx(file_bytes: bytes) -> str:
    """Extract text from a DOCX file, including paragraphs and tables."""
    text_parts = []
    try:
        doc = docx.Document(io.BytesIO(file_bytes))
        for para in doc.paragraphs:
            if para.text.strip():
                text_parts.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_cells_text = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                # Deduplicate consecutive identical cells from merged columns
                deduped = []
                for cell_text in row_cells_text:
                    if not deduped or deduped[-1] != cell_text:
                        deduped.append(cell_text)
                if deduped:
                    text_parts.append(" | ".join(deduped))
    except Exception as e:
        logger.error("Failed to read DOCX: %s", e)
        raise ValueError(f"Failed to read DOCX file format: {e}")
    text = "\n".join(text_parts)
    logger.debug("Successfully extracted %d characters from DOCX", len(text))
    return text.strip()

def extract_text(file_bytes: bytes, filename: str) -> str:
    """Route to appropriate extractor based on extension."""
    filename_lower = filename.lower()
    if filename_lower.endswith('.pdf'):
        return extract_text_from_pdf(file_bytes)
    elif filename_lower.endswith('.docx'):
        return extract_text_from_docx(file_bytes)
    elif filename_lower.endswith('.doc'):
        logger.warning("Unsupported legacy Word format rejected: %s", filename)
        raise ValueError("Unsupported file format: '.doc' legacy binary format is not supported. Please convert and upload your resume as '.docx' or '.pdf'.")
    else:
        logger.warning("Unsupported file format rejected: %s", filename)
        raise ValueError("Unsupported file format. Only '.pdf' and '.docx' files are supported.")
