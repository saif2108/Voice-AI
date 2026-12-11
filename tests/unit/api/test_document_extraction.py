from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from xymphony_api.document_extraction import MAX_UPLOAD_BYTES, extract_document
from xymphony_api.errors import AppError


@pytest.mark.parametrize("filename", ["facts.txt", "facts.md"])
def test_utf8_upload(filename: str) -> None:
    assert (
        extract_document(filename, b"\xef\xbb\xbfProject code: ZX-4821") == "Project code: ZX-4821"
    )


def test_docx_extracts_paragraphs() -> None:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Project ZX-4821</w:t></w:r></w:p></w:body></w:document>",
        )
    assert extract_document("facts.docx", buffer.getvalue()) == "Project ZX-4821"


def test_pdf_extracts_real_text_and_rejects_scanned_page() -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    empty = BytesIO()
    writer.write(empty)
    with pytest.raises(AppError, match="No readable text"):
        extract_document("scan.pdf", empty.getvalue())
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {
                    NameObject("/F1"): font,
                }
            )
        }
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (Project code ZX-4821) Tj ET")
    page[NameObject("/Contents")] = stream
    buffer = BytesIO()
    writer.write(buffer)
    assert "ZX-4821" in extract_document("facts.pdf", buffer.getvalue())


@pytest.mark.parametrize(
    "filename,data,code",
    [
        ("x" * 256 + ".txt", b"text", "invalid_document_name"),
        ("facts.exe", b"text", "unsupported_document"),
        ("facts.txt", b" ", "document_unreadable"),
        ("facts.txt", b"\xff\x00", "document_unreadable"),
        ("facts.pdf", b"not a PDF", "document_unreadable"),
        ("facts.docx", b"not a zip", "document_unreadable"),
        ("facts.txt", b"x" * (MAX_UPLOAD_BYTES + 1), "document_too_large"),
    ],
    ids=["filename", "extension", "blank", "binary", "invalid-pdf", "invalid-docx", "size"],
)
def test_rejects_unreadable_or_oversized_upload(filename: str, data: bytes, code: str) -> None:
    with pytest.raises(AppError) as error:
        extract_document(filename, data)
    assert error.value.code == code
