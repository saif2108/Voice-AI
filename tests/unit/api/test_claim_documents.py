"""PDF layout/content and actual scanner wire contract, without external services."""

import io
import socket
import struct
from concurrent.futures import ThreadPoolExecutor

import pytest
from pypdf import PdfReader

from xymphony_api.claims.evidence_files import EvidenceSettings, scan, validate_file
from xymphony_api.claims.fixtures import motor_schema
from xymphony_api.claims.summary_pdf import render_pdf
from xymphony_api.errors import AppError


def snapshot():
    return dict(
        claim_reference="CLM-SYNTHETIC-REVIEW",
        claim_revision=42,
        form_revision=31,
        schema_version=1,
        confirmed_at="2026-10-17T12:00:00+00:00",
        fields=[
            dict(
                label="Unicode description",
                value="Café Καλημέρα Москва नमस्ते مرحبا",
                managed_by_operator=False,
            ),
            dict(label="Optional field", value=None, managed_by_operator=False),
            dict(
                label="Long statement",
                value="Fictional <b>literal markup</b> and long statement. " * 150,
                managed_by_operator=False,
            ),
        ],
        requirements=[dict(label="Photos", status="completed")],
        evidence=[],
    )


def test_pdf_unicode_long_text_pagination_literal_markup_and_reproducibility(tmp_path):
    data = snapshot()
    content = render_pdf(data)
    path = tmp_path / "claim-summary.pdf"
    path.write_bytes(content)
    reader = PdfReader(io.BytesIO(content))
    assert len(reader.pages) >= 3
    extracted = "\n".join(page.extract_text() for page in reader.pages)
    assert "Café" in extracted and "Москва" in extracted
    assert "<b>literal markup</b>" in extracted
    assert "Not provided (optional)" in extracted
    assert "Claim revision 42" in extracted
    assert render_pdf(data) == content
    validate_file("intake.pdf", "application/pdf", content)


@pytest.mark.parametrize(
    "response,expected",
    [
        (b"stream: OK\0", "clean"),
        (b"stream: Synthetic FOUND\0", "infected"),
        (b"stream: ERROR\0", "unavailable"),
        (b"", "unavailable"),
        (b"stream: OK", "unavailable"),
    ],
)
def test_clamav_protocol_and_fail_closed_responses(response, expected):
    data = b"synthetic file bytes"
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]

        def receive():
            with server.accept()[0] as connection:
                connection.settimeout(2)

                def exact(size):
                    result = b""
                    while len(result) < size:
                        result += connection.recv(size - len(result))
                    return result

                assert exact(10) == b"zINSTREAM\0"
                result = b""
                while True:
                    size = struct.unpack("!I", exact(4))[0]
                    if not size:
                        break
                    result += exact(size)
                assert result == data
                connection.sendall(response)

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(receive)
            assert (
                scan(data, EvidenceSettings(scanner_host="127.0.0.1", scanner_port=port))
                == expected
            )
            future.result(timeout=3)


def test_existing_schema_serialization_does_not_gain_default_review_policy():
    original = motor_schema().model_dump(mode="json")
    assert all("document_review_required" not in r for r in original["requirements"])


def test_active_pdf_content_rejected():
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_js("app.alert('synthetic');")
    output = io.BytesIO()
    writer.write(output)
    content = output.getvalue()
    with pytest.raises(AppError):
        validate_file("unsafe.pdf", "application/pdf", content)
