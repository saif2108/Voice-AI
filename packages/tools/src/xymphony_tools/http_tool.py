"""Secure, allowlisted outbound HTTP tools built on aiohttp."""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import logging
import re
import socket
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from pydantic import JsonValue

from xymphony_contracts.tools import ToolCapability, ToolErrorCode
from xymphony_tools.domain import Tool, ToolExecutionContext, ToolOutput
from xymphony_tools.errors import ToolExecutionFailure

__all__ = ["DEFAULT_MAX_RESPONSE_BYTES", "HTTP_METHODS", "create_http_tool"]

logger = logging.getLogger(__name__)
DEFAULT_MAX_RESPONSE_BYTES = 1_000_000
MAX_REQUEST_BODY_BYTES = 1_000_000
MAX_REDIRECTS = 5
_MISSING_BODY = object()
_METADATA_IPS = {"168.63.129.16", "100.100.100.200"}
_METADATA_HOSTS = {
    "metadata",
    "metadata.google.internal",
    "metadata.google",
    "metadata.goog",
}
HTTP_METHODS = ("GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE")
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_FORBIDDEN_REQUEST_HEADERS = {
    "connection",
    "content-length",
    "host",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
_SECRET_REQUEST_HEADERS = {
    "authorization",
    "cookie",
    "proxy-authorization",
    "set-cookie",
}


class _HTTPPolicyError(ValueError):
    """A destination or request violates the configured HTTP policy."""


class _ResponseTooLarge(Exception):
    pass


def _normalize_host(host: str) -> str:
    value = host.lower()
    if value.endswith("."):
        value = value[:-1]
    if not value or "%" in value or any(ord(char) < 33 for char in value):
        raise _HTTPPolicyError("Invalid hostname.")
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        try:
            ascii_host = value.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise _HTTPPolicyError("Invalid hostname.") from exc
        if len(ascii_host) > 253 or any(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) is None
            for label in ascii_host.split(".")
        ):
            raise _HTTPPolicyError("Invalid hostname.") from None
        return ascii_host


def _parse_url(url: str, allowed_hosts: frozenset[str], allowed_ports: frozenset[int]) -> str:
    if (
        not isinstance(url, str)
        or len(url) > 8192
        or "\\" in url
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
    ):
        raise _HTTPPolicyError("Invalid URL.")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port if parsed.port is not None else 443
    except ValueError as exc:
        raise _HTTPPolicyError("Invalid URL.") from exc
    if (
        parsed.scheme.lower() != "https"
        or not host
        or parsed.netloc.endswith(":")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise _HTTPPolicyError("Only HTTPS URLs without credentials or fragments are allowed.")
    normalized = _normalize_host(host)
    if normalized in _METADATA_HOSTS:
        raise _HTTPPolicyError("Cloud metadata destinations are blocked.")
    try:
        _public_address(normalized)
    except _HTTPPolicyError:
        try:
            ipaddress.ip_address(normalized)
        except ValueError:
            pass
        else:
            raise _HTTPPolicyError("Destination resolves to a non-public IP address.") from None
    if normalized not in allowed_hosts:
        raise _HTTPPolicyError("Destination host is not allowlisted.")
    if port not in allowed_ports:
        raise _HTTPPolicyError("Destination port is not allowlisted.")
    # Normalize the authority used by aiohttp while preserving the hostname for TLS SNI.
    netloc = f"[{normalized}]" if ":" in normalized else normalized
    if port != 443:
        netloc = f"{netloc}:{port}"
    return urlunsplit(("https", netloc, parsed.path or "/", parsed.query, ""))


def _origin(url: str) -> tuple[str, str, int]:
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname or "", parsed.port or 443


def _public_address(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if "%" in value:
        raise _HTTPPolicyError("Scoped IP addresses are not allowed.")
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise _HTTPPolicyError("Destination resolved to an invalid IP address.") from exc
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if str(address) in _METADATA_IPS:
        raise _HTTPPolicyError("Cloud metadata destinations are blocked.")
    if isinstance(address, ipaddress.IPv6Address) and any(
        address in ipaddress.ip_network(network)
        for network in (
            "64:ff9b::/96",
            "64:ff9b:1::/48",
            "2001::/32",
            "2001:10::/28",
            "2001:20::/28",
            "2002::/16",
        )
    ):
        raise _HTTPPolicyError("Destination uses a prohibited IPv6 transition address.")
    if (
        not address.is_global
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or address.is_loopback
        or address.is_link_local
        or address.is_private
    ):
        raise _HTTPPolicyError("Destination resolves to a non-public IP address.")
    return address


class _PublicAllowlistResolver(AbstractResolver):
    """Resolve once, validate every result, and return only those pinned addresses."""

    def __init__(
        self,
        allowed_hosts: frozenset[str],
        resolver: Callable[[str, int], Any] | None = None,
    ) -> None:
        self._allowed_hosts = allowed_hosts
        self._resolver = resolver

    async def resolve(
        self, host: str, port: int = 0, family: int = socket.AF_INET
    ) -> list[ResolveResult]:
        normalized = _normalize_host(host)
        if normalized in _METADATA_HOSTS:
            raise _HTTPPolicyError("Cloud metadata destinations are blocked.")
        if normalized not in self._allowed_hosts:
            raise _HTTPPolicyError("Destination host is not allowlisted.")
        try:
            literal = ipaddress.ip_address(normalized)
        except ValueError:
            literal = None
        if literal is not None:
            addresses = [str(_public_address(str(literal)))]
        else:
            getaddrinfo = self._resolver
            if getaddrinfo is None:
                loop = asyncio.get_running_loop()
                records = await loop.getaddrinfo(
                    normalized,
                    port,
                    family=family,
                    type=socket.SOCK_STREAM,
                )
            else:
                result = getaddrinfo(normalized, port)
                records = await result if hasattr(result, "__await__") else result
            if len(records) > 64:
                raise _HTTPPolicyError("DNS returned too many destination addresses.")
            addresses = []
            for record in records:
                raw_address = record[4][0] if isinstance(record, tuple) else record
                canonical = str(_public_address(str(raw_address)))
                if canonical not in addresses:
                    addresses.append(canonical)
            if not addresses:
                raise OSError("No destination addresses were resolved.")

        return [
            ResolveResult(
                hostname=normalized,
                host=address,
                port=port,
                family=socket.AF_INET6 if ":" in address else socket.AF_INET,
                proto=socket.IPPROTO_TCP,
                flags=socket.AI_NUMERICHOST,
            )
            for address in addresses
        ]

    async def close(self) -> None:
        return None


def _validate_request(
    *,
    method: str,
    headers: Mapping[str, str] | None,
    query: Mapping[str, str | Sequence[str]] | None,
    body: Any,
) -> tuple[str, dict[str, str], dict[str, str | Sequence[str]] | None, bytes | None]:
    verb = method.upper() if isinstance(method, str) else ""
    if verb not in HTTP_METHODS:
        raise _HTTPPolicyError("Unsupported HTTP method.")
    request_headers: dict[str, str] = {}
    if headers is not None:
        if len(headers) > 64:
            raise _HTTPPolicyError("Too many request headers.")
        normalized_header_names: set[str] = set()
        for name, header_value in headers.items():
            if (
                not isinstance(name, str)
                or not isinstance(header_value, str)
                or not name
                or len(name) > 128
                or len(header_value) > 8192
                or re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name) is None
                or any(ord(ch) < 32 and ch != "\t" for ch in header_value)
                or name.lower() in _FORBIDDEN_REQUEST_HEADERS
                or name.lower() in _SECRET_REQUEST_HEADERS
                or re.search(
                    r"(?:^|[-_])(auth(?:orization)?|api[-_]?key|apikey|key|token|secret|cookie|credential|bearer)(?:$|[-_])",
                    name,
                    re.IGNORECASE,
                )
            ):
                raise _HTTPPolicyError("Invalid or unsupported request header.")
            lowered_name = name.lower()
            if lowered_name in normalized_header_names:
                raise _HTTPPolicyError("Duplicate request headers are not allowed.")
            normalized_header_names.add(lowered_name)
            request_headers[name] = header_value
        if sum(len(key) + len(value) for key, value in request_headers.items()) > 32_768:
            raise _HTTPPolicyError("Request headers exceed the 32 KB limit.")
    params: dict[str, str | Sequence[str]] | None = None
    if query is not None:
        if not isinstance(query, Mapping) or len(query) > 100:
            raise _HTTPPolicyError("Invalid query parameters.")
        params = {}
        for key, query_value in query.items():
            if (
                not isinstance(key, str)
                or not key
                or len(key) > 256
                or "\r" in key
                or "\n" in key
            ):
                raise _HTTPPolicyError("Invalid query parameters.")
            if isinstance(query_value, str):
                params[key] = query_value
            elif isinstance(query_value, Sequence) and not isinstance(
                query_value, (bytes, bytearray)
            ) and all(
                isinstance(item, str) for item in query_value
            ):
                params[key] = list(query_value)
            else:
                raise _HTTPPolicyError("Query values must be strings or lists of strings.")
        if len(urlencode(params, doseq=True)) > 8192:
            raise _HTTPPolicyError("Encoded query parameters exceed the 8 KB limit.")
    if body is not _MISSING_BODY and verb in {"GET", "HEAD"}:
        raise _HTTPPolicyError("GET and HEAD requests cannot include a body.")
    encoded_body: bytes | None = None
    if body is not _MISSING_BODY:
        try:
            encoded_body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeError) as exc:
            raise _HTTPPolicyError("Request body must be valid JSON.") from exc
        if len(encoded_body) > MAX_REQUEST_BODY_BYTES:
            raise _HTTPPolicyError("Request body exceeds the 1 MB limit.")
        if not any(key.lower() == "content-type" for key in request_headers):
            request_headers["Content-Type"] = "application/json"
    return verb, request_headers, params, encoded_body


def _response_body(content_type: str, body: bytes) -> tuple[str, JsonValue]:
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type.startswith("text/") or media_type in {
        "application/json",
        "application/xml",
        "application/javascript",
        "application/x-www-form-urlencoded",
    } or media_type.endswith("+json") or media_type.endswith("+xml"):
        try:
            text_body = body.decode("utf-8", errors="strict")
            return text_body, text_body
        except UnicodeDecodeError:
            pass
    encoded = base64.b64encode(body).decode("ascii")
    encoded_result: dict[str, JsonValue] = {"encoding": "base64", "data": encoded}
    return f"[base64 body: {encoded}]", encoded_result


def create_http_tool(
    *,
    name: str = "http_request",
    description: str = "Send an HTTPS request to a configured allowlisted host.",
    allowed_hosts: Sequence[str],
    allowed_ports: Sequence[int] = (443,),
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    organization_id: str | None = None,
    project_id: str | None = None,
) -> Tool:
    """Create a per-policy HTTP tool; host and port allowlists are mandatory.

    The tool accepts HTTPS only and does not inject configured credentials.
    Credential-like request headers are rejected. Its resolver validates DNS
    answers and supplies those addresses directly to aiohttp's connector.
    """
    if isinstance(allowed_hosts, str) or not allowed_hosts:
        raise ValueError("At least one allowed host is required.")
    if any(not isinstance(host, str) for host in allowed_hosts):
        raise ValueError("Allowed hosts must be hostnames or IP literals.")
    normalized_hosts = frozenset(_normalize_host(host) for host in allowed_hosts)
    if isinstance(allowed_ports, str) or not allowed_ports or any(
        isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535
        for port in allowed_ports
    ):
        raise ValueError("Allowed ports must be integers from 1 to 65535.")
    if (
        isinstance(max_response_bytes, bool)
        or not isinstance(max_response_bytes, int)
        or not 1 <= max_response_bytes <= DEFAULT_MAX_RESPONSE_BYTES
    ):
        raise ValueError("max_response_bytes must be between 1 byte and 1 MB.")
    port_set = frozenset(allowed_ports)
    if organization_id is not None and not organization_id.strip():
        raise ValueError("organization_id must not be empty.")
    if project_id is not None and not project_id.strip():
        raise ValueError("project_id must not be empty.")

    async def handler(
        *,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        query: dict[str, str | list[str]] | None = None,
        body: Any = _MISSING_BODY,
        context: ToolExecutionContext | None = None,
        cancel: Any = None,
    ) -> ToolOutput:
        if organization_id is not None and (
            context is None or context.organization_id != organization_id
        ):
            raise ToolExecutionFailure(
                ToolErrorCode.VALIDATION_FAILED,
                "HTTP tool is not configured for this organization.",
            )
        if project_id is not None and (context is None or context.project_id != project_id):
            raise ToolExecutionFailure(
                ToolErrorCode.VALIDATION_FAILED, "HTTP tool is not configured for this project."
            )
        if cancel is not None and cancel.cancelled:
            raise ToolExecutionFailure(
                ToolErrorCode.CANCELLED, "HTTP request was cancelled before start."
            )
        try:
            verb, request_headers, params, encoded_body = _validate_request(
                method=method, headers=headers, query=query, body=body
            )
            current_url = _parse_url(url, normalized_hosts, port_set)
            if params is not None:
                query_length = len(urlencode(params, doseq=True))
                if len(current_url) + query_length > 8192:
                    raise _HTTPPolicyError("Request URL and query exceed the 8 KB limit.")
            resolver = _PublicAllowlistResolver(normalized_hosts)
        except _HTTPPolicyError as exc:
            raise ToolExecutionFailure(ToolErrorCode.VALIDATION_FAILED, str(exc)) from None

        started = time.monotonic()
        connector = aiohttp.TCPConnector(
            resolver=resolver,
            use_dns_cache=False,
            limit=1,
            ssl=True,
        )
        timeout = aiohttp.ClientTimeout(total=None)
        response: aiohttp.ClientResponse | None = None
        visited: set[str] = set()
        redirects = 0
        try:
            async with aiohttp.ClientSession(
                connector=connector,
                timeout=timeout,
                trust_env=False,
                auto_decompress=True,
                cookie_jar=aiohttp.DummyCookieJar(),
            ) as session:
                while True:
                    if cancel is not None and cancel.cancelled:
                        raise ToolExecutionFailure(
                            ToolErrorCode.CANCELLED, "HTTP request was cancelled."
                        )
                    if current_url in visited:
                        raise _HTTPPolicyError("Redirect loop rejected.")
                    visited.add(current_url)
                    response = await session.request(
                        verb,
                        current_url,
                        headers=request_headers,
                        params=params if redirects == 0 else None,
                        data=encoded_body,
                        allow_redirects=False,
                    )
                    if response.status not in _REDIRECT_STATUSES:
                        break
                    redirect_status = response.status
                    location = response.headers.get("Location")
                    response.close()
                    response = None
                    if (
                        not location
                        or len(location) > 8192
                        or any(
                            char.isspace() or ord(char) < 32 or ord(char) == 127
                            for char in location
                        )
                        or "\\" in location
                        or redirects >= MAX_REDIRECTS
                    ):
                        raise _HTTPPolicyError("Redirect rejected or redirect limit exceeded.")
                    next_url = urljoin(current_url, location)
                    try:
                        next_url = _parse_url(next_url, normalized_hosts, port_set)
                    except _HTTPPolicyError as exc:
                        raise _HTTPPolicyError("Redirect destination rejected by policy.") from exc
                    if _origin(next_url) != _origin(current_url):
                        raise _HTTPPolicyError("Cross-origin redirects are not allowed.")
                    if (redirect_status == 303 and verb != "HEAD") or (
                        redirect_status in {301, 302} and verb == "POST"
                    ):
                        verb = "GET"
                        encoded_body = None
                        request_headers = {
                            key: value
                            for key, value in request_headers.items()
                            if key.lower() != "content-type"
                        }
                    current_url = next_url
                    redirects += 1

                assert response is not None
                content_length = response.headers.get("Content-Length")
                if verb != "HEAD" and content_length is not None:
                    try:
                        if not content_length.isascii() or not content_length.isdecimal():
                            raise OSError("Invalid response content length.")
                        if int(content_length) > max_response_bytes:
                            raise _ResponseTooLarge
                    except ValueError:
                        raise OSError("Invalid response content length.") from None
                collected = bytearray()
                if verb != "HEAD":
                    async for chunk in response.content.iter_chunked(16_384):
                        if len(collected) + len(chunk) > max_response_bytes:
                            raise _ResponseTooLarge
                        collected.extend(chunk)
                content_type = response.headers.get("Content-Type", "")
                status = response.status
                body_output, structured_body = _response_body(content_type, bytes(collected))
                filtered_response_headers: dict[str, JsonValue] = {}
                for key, value in response.headers.items():
                    if key.lower() == "content-type":
                        filtered_response_headers[key.lower()] = value
                if verb == "HEAD" and "Content-Length" in response.headers:
                    filtered_response_headers["content-length"] = response.headers[
                        "Content-Length"
                    ]
                elif verb != "HEAD":
                    filtered_response_headers["content-length"] = str(len(collected))
                result: dict[str, JsonValue] = {
                    "status_code": status,
                    "headers": filtered_response_headers,
                    "body": structured_body,
                }
                logger.info(
                    "http_tool_completed",
                    extra={
                        "tool_name": name,
                        "method": verb,
                        "target_host": urlsplit(current_url).hostname,
                        "status_code": status,
                        "duration_ms": round((time.monotonic() - started) * 1000),
                    },
                )
                header_text = "".join(
                    f"{key}: {value}\n" for key, value in filtered_response_headers.items()
                )
                prefix = f"HTTP {status}\n{header_text}\n"
                if isinstance(structured_body, dict):
                    body_output = f"Body encoding: base64\n{body_output}"
                return ToolOutput(output=prefix + body_output, result=result)
        except ToolExecutionFailure:
            if response is not None:
                response.close()
            raise
        except _HTTPPolicyError as exc:
            if response is not None:
                response.close()
            raise ToolExecutionFailure(ToolErrorCode.VALIDATION_FAILED, str(exc)) from None
        except _ResponseTooLarge:
            if response is not None:
                response.close()
            raise ToolExecutionFailure(
                ToolErrorCode.EXECUTION_FAILED,
                f"HTTP response exceeded the {max_response_bytes}-byte limit.",
            ) from None
        except asyncio.CancelledError:
            if response is not None:
                response.close()
            raise
        except aiohttp.ClientError as exc:
            if response is not None:
                response.close()
            logger.warning(
                "http_tool_failed",
                extra={
                    "tool_name": name,
                    "method": verb,
                    "target_host": urlsplit(current_url).hostname,
                    "error_category": type(exc).__name__,
                },
            )
            raise ToolExecutionFailure(
                ToolErrorCode.EXECUTION_FAILED, "Outbound HTTP request failed."
            ) from None
        except OSError:
            if response is not None:
                response.close()
            raise ToolExecutionFailure(
                ToolErrorCode.EXECUTION_FAILED, "Outbound HTTP request failed."
            ) from None
        finally:
            if response is not None:
                response.release()
            await connector.close()

    parameters: dict[str, JsonValue] = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "minLength": 1, "maxLength": 8192},
            "method": {"type": "string", "enum": list(HTTP_METHODS)},
            "headers": {"type": "object", "additionalProperties": {"type": "string"}},
            "query": {
                "type": "object",
                "additionalProperties": {"type": ["string", "array"]},
            },
            "body": {"type": ["object", "array", "string", "number", "boolean", "null"]},
        },
        "required": ["url"],
        "additionalProperties": False,
    }
    return Tool(
        name=name, description=description, parameters=parameters, handler=handler,
        capability=ToolCapability(
            source="external", risk="write", side_effect="write", idempotent=False
        ),
    )
