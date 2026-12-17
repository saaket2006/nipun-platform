import io
import os
import zipfile
from typing import Optional, Set
import PyPDF2
import docx
import logging

from backend.config import settings

logger = logging.getLogger("resume_screener")


def _get_int_setting(name: str, default: int) -> int:
    """Resolve an integer bound from settings, environment, or default."""
    val = getattr(settings, name, None)
    if val is not None:
        return int(val)
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


MAX_PDF_PAGES: int = _get_int_setting("MAX_PDF_PAGES", 50)
MAX_EXTRACTED_TEXT_CHARS: int = _get_int_setting("MAX_EXTRACTED_TEXT_CHARS", 200_000)
MAX_DOCX_ENTRIES: int = _get_int_setting("MAX_DOCX_ENTRIES", 200)
MAX_DOCX_UNCOMPRESSED_BYTES: int = _get_int_setting("MAX_DOCX_UNCOMPRESSED_BYTES", 20 * 1024 * 1024)
MAX_DOCX_COMPRESSION_RATIO: int = _get_int_setting("MAX_DOCX_COMPRESSION_RATIO", 100)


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

def _validate_extracted_text_length(current_length: int, max_chars: int) -> None:
    """Reject extracted text that exceeds the configured character bound."""
    if current_length > max_chars:
        raise ValueError(
            f"Extracted text exceeds the maximum allowed length of {max_chars} characters."
        )


def _validate_docx_archive(
    file_bytes: bytes,
    max_entries: int,
    max_uncompressed_bytes: int,
    max_compression_ratio: int,
) -> None:
    """Validate DOCX ZIP signature, required OOXML entries, and expansion bounds."""
    if not file_bytes:
        raise ValueError("Uploaded DOCX file is empty.")
    if not file_bytes.startswith(b"PK\x03\x04"):
        raise ValueError("Invalid DOCX file signature.")

    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
            infos = zf.infolist()
            if not infos:
                raise ValueError("DOCX archive is empty.")
            if len(infos) > max_entries:
                raise ValueError(
                    f"DOCX archive exceeds the maximum allowed entry count of {max_entries}."
                )

            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise ValueError("Invalid DOCX structure: missing required OOXML parts.")

            total_uncompressed = 0
            total_compressed = 0
            for info in infos:
                if info.file_size < 0 or info.compress_size < 0:
                    raise ValueError("Invalid or corrupted DOCX archive.")
                total_uncompressed += info.file_size
                total_compressed += info.compress_size
                if info.file_size > max_uncompressed_bytes or total_uncompressed > max_uncompressed_bytes:
                    raise ValueError("DOCX archive exceeds the maximum allowed uncompressed size.")
                if info.file_size > 0:
                    if (
                        info.compress_size == 0
                        or (info.file_size / info.compress_size) > max_compression_ratio
                    ):
                        raise ValueError("DOCX archive exceeds the maximum allowed compression ratio.")

            if total_uncompressed > 0 and (
                total_compressed == 0
                or (total_uncompressed / total_compressed) > max_compression_ratio
            ):
                raise ValueError("DOCX archive exceeds the maximum allowed compression ratio.")
    except ValueError:
        raise
    except Exception as e:
        logger.error("Failed to validate DOCX archive: %s", e)
        raise ValueError("Invalid or corrupted DOCX file.")


def extract_text_from_pdf(
    file_bytes: bytes,
    *,
    max_pages: Optional[int] = None,
    max_text_chars: Optional[int] = None,
) -> str:
    """Validate and extract bounded text from a PDF file."""
    effective_max_pages = MAX_PDF_PAGES if max_pages is None else max_pages
    effective_max_chars = MAX_EXTRACTED_TEXT_CHARS if max_text_chars is None else max_text_chars

    if not file_bytes:
        raise ValueError("Uploaded PDF file is empty.")
    if not file_bytes.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF file signature.")

    text_parts: list[str] = []
    total_chars = 0
    try:
        reader = PyPDF2.PdfReader(io.BytesIO(file_bytes), strict=False)
        if reader.is_encrypted:
            raise ValueError("Encrypted or password-protected PDF files are not supported.")

        num_pages = len(reader.pages)
        if num_pages == 0:
            raise ValueError("PDF file contains no pages.")
        if num_pages > effective_max_pages:
            raise ValueError(
                f"PDF exceeds the maximum allowed page count of {effective_max_pages}."
            )

        for page in reader.pages:
            extracted = page.extract_text()
            if extracted:
                stripped = extracted.strip()
                if stripped:
                    sep = 1 if text_parts else 0
                    total_chars += sep + len(stripped)
                    _validate_extracted_text_length(total_chars, effective_max_chars)
                    text_parts.append(stripped)
    except ValueError:
        raise
    except Exception as e:
        logger.error("Failed to read PDF: %s", e)
        raise ValueError("Invalid or corrupted PDF file.")

    text = "\n".join(text_parts).strip()
    logger.debug("Successfully extracted %d characters from PDF", len(text))
    return text


def extract_text_from_docx(
    file_bytes: bytes,
    *,
    max_entries: Optional[int] = None,
    max_uncompressed_bytes: Optional[int] = None,
    max_compression_ratio: Optional[int] = None,
    max_text_chars: Optional[int] = None,
) -> str:
    """Validate and extract bounded text from a DOCX file, including paragraphs and tables."""
    effective_max_entries = MAX_DOCX_ENTRIES if max_entries is None else max_entries
    effective_max_uncompressed = (
        MAX_DOCX_UNCOMPRESSED_BYTES if max_uncompressed_bytes is None else max_uncompressed_bytes
    )
    effective_max_ratio = (
        MAX_DOCX_COMPRESSION_RATIO if max_compression_ratio is None else max_compression_ratio
    )
    effective_max_chars = MAX_EXTRACTED_TEXT_CHARS if max_text_chars is None else max_text_chars

    _validate_docx_archive(
        file_bytes,
        max_entries=effective_max_entries,
        max_uncompressed_bytes=effective_max_uncompressed,
        max_compression_ratio=effective_max_ratio,
    )

    text_parts: list[str] = []
    total_chars = 0

    def _append_part(part: str) -> None:
        nonlocal total_chars
        sep = 1 if text_parts else 0
        total_chars += sep + len(part)
        _validate_extracted_text_length(total_chars, effective_max_chars)
        text_parts.append(part)

    try:
        doc = docx.Document(io.BytesIO(file_bytes))
        for para in doc.paragraphs:
            stripped = para.text.strip()
            if stripped:
                _append_part(stripped)
        for table in doc.tables:
            for row in table.rows:
                row_cells_text = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                # Deduplicate consecutive identical cells from merged columns
                deduped = []
                for cell_text in row_cells_text:
                    if not deduped or deduped[-1] != cell_text:
                        deduped.append(cell_text)
                if deduped:
                    _append_part(" | ".join(deduped))
    except ValueError:
        raise
    except Exception as e:
        logger.error("Failed to read DOCX: %s", e)
        raise ValueError("Invalid or corrupted DOCX file.")

    text = "\n".join(text_parts).strip()
    logger.debug("Successfully extracted %d characters from DOCX", len(text))
    return text


def extract_text(file_bytes: bytes, filename: str) -> str:
    """Route to appropriate extractor based on extension."""
    filename_lower = (filename or "").strip().lower()
    if filename_lower.endswith(".pdf"):
        return extract_text_from_pdf(file_bytes)
    elif filename_lower.endswith(".docx"):
        return extract_text_from_docx(file_bytes)
    elif filename_lower.endswith(".doc"):
        logger.warning("Unsupported legacy Word format rejected: %s", filename)
        raise ValueError(
            "Unsupported file format: '.doc' legacy binary format is not supported. Please convert and upload your resume as '.docx' or '.pdf'."
        )
    else:
        logger.warning("Unsupported file format rejected: %s", filename)
        raise ValueError("Unsupported file format. Only '.pdf' and '.docx' files are supported.")
