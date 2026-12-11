"""Bounded text extraction; uploaded filenames are never used as filesystem paths."""

from io import BytesIO
from pathlib import PurePath
from xml.etree import ElementTree
from zipfile import ZipFile

from pypdf import PdfReader

from xymphony_api.errors import AppError

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 1_000_000


def extract_document(filename: str, data: bytes) -> str:
    if not filename.strip() or len(filename) > 255:
        raise AppError(
            code="invalid_document_name",
            message="Filename must contain 1 to 255 characters.",
            status_code=422,
        )
    extension = PurePath(filename).suffix.lower()
    if extension not in {".txt", ".md", ".pdf", ".docx", ".csv", ".json"}:
        raise AppError(
            code="unsupported_document",
            message="Choose TXT, MD, PDF, DOCX, CSV or JSON.",
            status_code=415,
        )
    if len(data) > MAX_UPLOAD_BYTES:
        raise AppError(
            code="document_too_large", message="Maximum upload size is 10 MB.", status_code=413
        )
    try:
        if extension in {".txt", ".md", ".csv", ".json"}:
            content = data.decode("utf-8-sig")
            if "\x00" in content:
                raise ValueError("Binary content")
            if extension in {".csv", ".json"}:
                from xymphony_api.structured_data import parse_dataset

                parse_dataset(content, extension)
        elif extension == ".pdf":
            if not data.startswith(b"%PDF-"):
                raise ValueError("Invalid PDF signature")
            reader = PdfReader(BytesIO(data))
            if reader.is_encrypted or len(reader.pages) > 500:
                raise ValueError("Encrypted or oversized PDF")
            parts = []
            length = 0
            for page in reader.pages:
                text = page.extract_text() or ""
                length += len(text)
                if length > MAX_TEXT_CHARS:
                    raise ValueError("Extracted text too large")
                parts.append(text)
            content = "\n".join(parts)
        else:
            with ZipFile(BytesIO(data)) as archive:
                entry = archive.getinfo("word/document.xml")
                if entry.file_size > MAX_UPLOAD_BYTES:
                    raise ValueError("Expanded document too large")
                xml = archive.read(entry)
            if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                raise ValueError("Unsafe XML")
            root = ElementTree.fromstring(xml)
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            content = "\n".join(
                "".join(node.text or "" for node in paragraph.iter(f"{ns}t"))
                for paragraph in root.iter(f"{ns}p")
            )
        if not content.strip() or len(content) > MAX_TEXT_CHARS:
            raise ValueError("Empty or oversized text")
    except Exception as exc:
        raise AppError(
            code="document_unreadable",
            status_code=422,
            message="No readable text could be extracted. Use UTF-8 text or an unencrypted "
            "text-based PDF/DOCX (scanned PDFs require OCR).",
        ) from exc
    return content.strip()
