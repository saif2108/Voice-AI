"""Bounded content validation and optional real ClamAV INSTREAM integration.

Validation is not malware scanning. No configured scanner means unavailable.
No filesystem path or client-selected object key enters the storage contract.
"""

import hashlib
import io
import re
import socket
import struct
import warnings
from time import monotonic
from typing import Literal

from PIL import Image
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

from xymphony_api.errors import AppError

MAX_BYTES = 5 * 1024 * 1024
MAX_COUNT = 20
MAX_CLAIM_BYTES = 40 * 1024 * 1024
ScanResult = Literal["clean", "infected", "unavailable"]


class EvidenceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLAIM_", extra="ignore")
    scanner_host: str | None = None
    scanner_port: int = Field(default=3310, ge=1, le=65535)
    scanner_timeout_seconds: int = Field(default=10, ge=1, le=30)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_error(code: str = "evidence_invalid_file") -> AppError:
    return AppError(code=code, message="Use a valid PDF, PNG or JPEG, up to 5 MiB", status_code=422)


def validate_file(filename: str, declared: str, data: bytes) -> tuple[str, str]:
    if not data or len(data) > MAX_BYTES:
        raise file_error("evidence_size_invalid")
    # Reject traversal/double extensions instead of silently normalizing ambiguity.
    if not re.fullmatch(r"[\w ()-]{1,110}\.(pdf|png|jpg|jpeg)", filename, re.IGNORECASE):
        raise file_error("evidence_filename_invalid")
    extension = filename.rsplit(".", 1)[1].lower()
    media = (
        "application/pdf"
        if extension == "pdf"
        else "image/png"
        if extension == "png"
        else "image/jpeg"
    )
    if declared != media:
        raise file_error("evidence_mime_invalid")
    try:
        if media == "application/pdf":
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
                raise ValueError("signature")
            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
                raise ValueError("pages")
            # Inspect resolved PDF names, including escaped names and indirect
            # objects. Raw substring scanning confuses compressed font bytes
            # with actions and misses escaped dictionary names.
            pending = [reader.trailer]
            visited: set[tuple[int, int]] = set()
            forbidden = {
                "/JavaScript",
                "/JS",
                "/Launch",
                "/EmbeddedFile",
                "/OpenAction",
                "/AA",
                "/RichMedia",
                "/AcroForm",
                "/SubmitForm",
                "/ImportData",
                "/GoToR",
            }
            for _ in range(20000):
                if not pending:
                    break
                item = pending.pop()
                if isinstance(item, IndirectObject):
                    reference = (item.idnum, item.generation)
                    if reference in visited:
                        continue
                    visited.add(reference)
                    pending.append(item.get_object())
                elif isinstance(item, DictionaryObject):
                    if forbidden.intersection(item.keys()):
                        raise ValueError("active content")
                    pending.extend(item.values())
                elif isinstance(item, ArrayObject):
                    pending.extend(item)
                elif isinstance(item, NameObject) and str(item) in forbidden:
                    raise ValueError("active content")
            if pending:
                raise ValueError("PDF object limit")
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    if image.format != ("PNG" if extension == "png" else "JPEG"):
                        raise ValueError("signature")
                    if image.width * image.height > 20_000_000:
                        raise ValueError("pixels")
                    image.verify()
    except Exception as exc:
        raise file_error() from exc
    return filename, media


def scan(data: bytes, settings: EvidenceSettings | None = None) -> ScanResult:
    config = settings or EvidenceSettings()
    if not config.scanner_host:
        return "unavailable"
    try:
        deadline = monotonic() + config.scanner_timeout_seconds
        with socket.create_connection(
            (config.scanner_host, config.scanner_port), timeout=config.scanner_timeout_seconds
        ) as connection:
            connection.settimeout(config.scanner_timeout_seconds)
            connection.sendall(b"zINSTREAM\0")
            for start in range(0, len(data), 65536):
                connection.settimeout(max(0.001, deadline - monotonic()))
                chunk = data[start : start + 65536]
                connection.sendall(struct.pack("!I", len(chunk)) + chunk)
            connection.sendall(struct.pack("!I", 0))
            response = b""
            while b"\0" not in response and len(response) < 1024:
                connection.settimeout(max(0.001, deadline - monotonic()))
                part = connection.recv(1024 - len(response))
                if not part:
                    break
                response += part
            if response.endswith(b"\0") and response.strip(b"\0\r\n") == b"stream: OK":
                return "clean"
            if response.startswith(b"stream: ") and response.endswith(b" FOUND\0"):
                return "infected"
    except OSError:
        pass
    return "unavailable"
