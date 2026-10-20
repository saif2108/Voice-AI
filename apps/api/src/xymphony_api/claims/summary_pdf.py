"""Intake summary from an immutable safe snapshot; never client HTML."""

import io
import re
from pathlib import Path
from threading import Lock
from typing import Any
from xml.sax.saxutils import escape

import arabic_reshaper  # type: ignore[import-untyped]
from bidi.algorithm import get_display  # type: ignore[import-untyped]
from reportlab.lib import colors  # type: ignore[import-untyped]
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # type: ignore[import-untyped]
from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer  # type: ignore[import-untyped]

_lock = Lock()
_fonts = ("NotoSans", "NotoSansArabic", "NotoSansDevanagari")


def text(value: Any) -> str:
    """Escape all untrusted markup and use a font that actually contains each glyph."""
    output = []
    run = ""
    last_font = ""

    def flush() -> None:
        nonlocal run
        if run:
            output.append(f'<font name="{last_font}">{escape(run)}</font>')
            run = ""

    for character in str(value):
        if character in "\r\n":
            flush()
            output.append("<br/>")
            continue
        if ord(character) < 32:
            character = " "
        font = next(
            (
                name
                for name in _fonts
                if ord(character) in pdfmetrics.getFont(name).face.charToGlyph
            ),
            None,
        )
        if font is None:
            flush()
            # Do not silently omit unsupported characters from a legal record.
            output.append(escape(f"[U+{ord(character):04X}]"))
        else:
            if last_font != font:
                flush()
                last_font = font
            run += character
    flush()
    return "".join(output)


def render_pdf(snapshot: dict[str, Any]) -> bytes:
    with _lock:
        for name in _fonts:
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(
                    TTFont(name, str(Path(__file__).with_name("fonts") / f"{name}-Regular.ttf"))
                )
        styles = getSampleStyleSheet()
        body = ParagraphStyle(
            "ClaimBody",
            fontName="NotoSans",
            fontSize=10,
            leading=16,
            spaceAfter=8,
            wordWrap="CJK",
            shaping=True,
        )
        heading = ParagraphStyle(
            "ClaimHeading",
            parent=body,
            fontSize=15,
            leading=21,
            textColor=colors.HexColor("#13374b"),
            spaceBefore=14,
            spaceAfter=10,
        )
        story: list[Any] = [
            Paragraph("Claim intake summary", styles["Title"]),
            Paragraph(
                "Customer-confirmed intake record. This is not insurer submission, "
                "approval or acceptance.",
                body,
            ),
            Paragraph(text(snapshot["claim_reference"]), heading),
            Paragraph(
                f"Claim revision {snapshot['claim_revision']} | "
                f"Form revision {snapshot['form_revision']} | "
                f"Schema version {snapshot['schema_version']}",
                body,
            ),
            Paragraph(
                "Confirmed: "
                + text(snapshot.get("confirmed_at", "Recorded in confirmation history")),
                body,
            ),
            Paragraph(
                "Export generation requested: "
                + text(
                    snapshot.get(
                        "generated_at", snapshot.get("confirmed_at", "Recorded in export history")
                    )
                ),
                body,
            ),
        ]
        for field in snapshot["fields"]:
            story.append(Paragraph(text(field["label"]), heading))
            value = (
                "Managed and reviewed by your operator"
                if field.get("managed_by_operator")
                else field.get("value")
            )
            raw = str(
                "Not applicable"
                if field.get("status") == "not_applicable"
                else "Not provided (optional)"
                if value is None
                else value
            )
            # Separate Arabic runs for bidi presentation; do not shape already
            # reshaped presentation glyphs a second time. Other scripts retain
            # HarfBuzz shaping. Logical Unicode remains in the source snapshot.
            for run in re.split(
                r"([\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff][\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\s]*)",
                raw,
            ):
                if not run:
                    continue
                if re.search(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]", run):
                    arabic = ParagraphStyle(
                        "ArabicValue",
                        parent=body,
                        fontName="NotoSansArabic",
                        shaping=False,
                        alignment=2,
                    )
                    story.append(
                        Paragraph(escape(get_display(arabic_reshaper.reshape(run))), arabic)
                    )
                else:
                    story.append(Paragraph(text(run), body))
        story.extend([Spacer(1, 12), Paragraph("Supporting evidence", heading)])
        for evidence in snapshot["evidence"]:
            story.append(
                Paragraph(
                    text(
                        f"{evidence['requirement_id']}: {evidence['filename']} - "
                        f"scan {evidence['scan_status']}, review {evidence['review_status']}"
                    ),
                    body,
                )
            )
            story.append(Paragraph("SHA-256: " + text(evidence["content_hash"]), body))
        for requirement in snapshot["requirements"]:
            story.append(Paragraph(text(f"{requirement['label']}: {requirement['status']}"), body))
        output = io.BytesIO()

        def footer(canvas: Any, document: Any) -> None:
            canvas.setFont("Helvetica", 8)
            canvas.setFillColor(colors.HexColor("#475569"))
            canvas.drawString(48, 28, "Private intake summary - retain securely")
            canvas.drawRightString(547, 28, f"Page {document.page}")

        SimpleDocTemplate(
            output,
            pagesize=(595, 842),
            rightMargin=48,
            leftMargin=48,
            topMargin=45,
            bottomMargin=48,
            title="Claim intake summary",
            author="Xymphony Voice",
            invariant=True,
        ).build(story, onFirstPage=footer, onLaterPages=footer)
        return output.getvalue()
