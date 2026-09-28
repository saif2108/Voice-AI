from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncIterator, Callable
from typing import Any
from urllib.parse import urlsplit

import aiohttp
import pytest

from xymphony_contracts.llm import LLMToolCall
from xymphony_contracts.tools import ToolErrorCode
from xymphony_tools import Tool, ToolExecutionContext, ToolExecutor, ToolRegistry, create_http_tool
from xymphony_tools.http_tool import DEFAULT_MAX_RESPONSE_BYTES, HTTP_METHODS


class FakeContent:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.read = False

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        del size
        self.read = True
        for chunk in self.chunks:
            yield chunk


class FakeResponse:
    def __init__(
        self,
        status: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status = status
        self.headers = headers or {"Content-Type": "application/json"}
        self.content: Any = FakeContent(chunks or [b'{"ok":true}'])
        self.released = False
        self.closed = False

    def release(self) -> None:
        self.released = True

    def close(self) -> None:
        self.closed = True


class FakeConnector:
    instances: list[FakeConnector] = []

    def __init__(self, *, resolver: Any, **kwargs: Any) -> None:
        self.resolver = resolver
        self.kwargs = kwargs
        self.closed = False
        self.__class__.instances.append(self)

    async def close(self) -> None:
        self.closed = True


class FakeSession:
    responses: list[FakeResponse] = []
    requests: list[dict[str, Any]] = []
    stalled: asyncio.Event | None = None
    cleanup: asyncio.Event | None = None

    def __init__(self, *, connector: FakeConnector, **kwargs: Any) -> None:
        self.connector = connector
        self.kwargs = kwargs

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        parsed = urlsplit(url)
        host = parsed.hostname
        addresses = await self.connector.resolver.resolve(
            host, parsed.port or 443, socket.AF_UNSPEC
        )
        self.requests.append(
            {
                "method": method,
                "url": url,
                "connected_addresses": [record["host"] for record in addresses],
                **kwargs,
            }
        )
        if self.stalled is not None:
            try:
                await self.stalled.wait()
            finally:
                if self.cleanup is not None:
                    self.cleanup.set()
        return self.responses.pop(0)


@pytest.fixture(autouse=True)
def reset_fake_http(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeConnector.instances.clear()
    FakeSession.responses.clear()
    FakeSession.requests.clear()
    FakeSession.stalled = None
    FakeSession.cleanup = None
    monkeypatch.setattr(aiohttp, "TCPConnector", FakeConnector)
    monkeypatch.setattr(aiohttp, "ClientSession", FakeSession)
    _set_dns(monkeypatch, _public_getaddrinfo)


def _tool(*, hosts: tuple[str, ...] = ("api.example",), **kwargs: Any) -> Tool:
    return create_http_tool(name="http", allowed_hosts=hosts, **kwargs)


def _call(arguments: dict[str, Any]) -> LLMToolCall:
    return LLMToolCall(id="http-call", name="http", arguments=json.dumps(arguments))


def _registry(tool: Tool) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(tool)
    return registry


def _public_getaddrinfo(host: str, port: int, **kwargs: Any) -> list[tuple[Any, ...]]:
    del host, kwargs
    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("93.184.216.34", port))]


def _records(*addresses: str) -> list[tuple[Any, ...]]:
    return [
        (
            socket.AF_INET6 if ":" in address else socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            (address, 443),
        )
        for address in addresses
    ]


def _set_dns(
    monkeypatch: pytest.MonkeyPatch,
    callback: Callable[..., list[tuple[Any, ...]]],
) -> None:
    async def getaddrinfo(
        _loop: asyncio.BaseEventLoop,
        host: str,
        port: int,
        **kwargs: Any,
    ) -> list[tuple[Any, ...]]:
        return callback(host, port, **kwargs)

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)


@pytest.mark.asyncio
async def test_https_request_uses_allowlist_query_headers_json_body_and_preserves_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_dns(monkeypatch, _public_getaddrinfo)
    FakeSession.responses.append(
        FakeResponse(
            503,
            {"Content-Type": "application/json", "Set-Cookie": "secret"},
            [b'{"down":true}'],
        )
    )

    result = await ToolExecutor(_registry(_tool(hosts=("API.EXAMPLE.",)))).execute(
        _call({
            "url": "https://api.example/v1/items",
            "method": "POST",
            "headers": {"X-Request": "safe"},
            "query": {"q": "a b", "tag": ["x", "y"]},
            "body": {"hello": "world"},
        })
    )

    assert result.success
    assert result.result == {
        "status_code": 503,
        "headers": {"content-type": "application/json", "content-length": "13"},
        "body": '{"down":true}',
    }
    assert result.output.startswith("HTTP 503\ncontent-type: application/json\n")
    request = FakeSession.requests[0]
    assert request["method"] == "POST"
    assert request["connected_addresses"] == ["93.184.216.34"]
    assert request["params"] == {"q": "a b", "tag": ["x", "y"]}
    assert request["headers"]["X-Request"] == "safe"
    assert request["data"] == b'{"hello": "world"}'
    assert request["allow_redirects"] is False
    assert FakeConnector.instances[0].kwargs["use_dns_cache"] is False
    assert FakeConnector.instances[0].closed


@pytest.mark.asyncio
async def test_custom_allowed_port_is_explicit_and_enforced() -> None:
    denied = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example:8443/"})
    )
    assert denied.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests

    FakeSession.responses.append(FakeResponse())
    tool = _tool(allowed_ports=(8443,))
    allowed = await ToolExecutor(_registry(tool)).execute(
        _call({"url": "https://api.example:8443/"})
    )
    assert allowed.success
    assert FakeSession.requests[0]["url"] == "https://api.example:8443/"


@pytest.mark.parametrize("method", HTTP_METHODS)
@pytest.mark.asyncio
async def test_supported_methods_are_executed(method: str) -> None:
    FakeSession.responses.append(FakeResponse())
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/", "method": method})
    )
    assert result.success
    assert FakeSession.requests[0]["method"] == method


@pytest.mark.parametrize(
    "url",
    [
        "http://api.example/",
        "file:///etc/passwd",
        "https://user:pass@api.example/",
        "https://api.example:444/",
        "https://api.example/#fragment",
        "https:///missing-host",
        "https://api.example:0/",
        "https://api.example:/",
        "https://api.example:bad/",
    ],
)
@pytest.mark.asyncio
async def test_rejects_unsafe_or_invalid_urls_before_network(url: str) -> None:
    result = await ToolExecutor(_registry(_tool())).execute(_call({"url": url}))
    assert not result.success
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.2.3.4",
        "169.254.169.254",
        "168.63.129.16",
        "100.100.100.200",
        "0.0.0.0",
        "240.0.0.1",
        "224.0.0.1",
        "::1",
        "::",
        "fc00::1",
        "fe80::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "64:ff9b::a9fe:a9fe",
        "2001::1",
        "2002:a9fe:a9fe::1",
    ],
)
@pytest.mark.asyncio
async def test_rejects_private_and_special_dns_destinations(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    _set_dns(monkeypatch, lambda *_args, **_kwargs: _records(address))
    FakeSession.responses.append(FakeResponse())
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert not result.success
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.asyncio
async def test_rejects_mixed_public_and_private_dns_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_dns(monkeypatch, lambda *_args, **_kwargs: _records("93.184.216.34", "192.168.0.2"))
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.asyncio
async def test_localhost_dns_alias_is_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_dns(monkeypatch, lambda *_args, **_kwargs: _records("127.0.0.1"))
    result = await ToolExecutor(_registry(_tool(hosts=("localhost",)))).execute(
        _call({"url": "https://localhost/"})
    )
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.asyncio
async def test_cloud_metadata_hostname_is_blocked_even_if_allowlisted() -> None:
    tool = _tool(hosts=("metadata.google.internal",))
    result = await ToolExecutor(_registry(tool)).execute(
        _call({"url": "https://metadata.google.internal/computeMetadata/v1/"})
    )
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.asyncio
async def test_dns_failure_and_rebinding_are_rejected_before_followup_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failed_lookup(*_args: Any, **_kwargs: Any) -> list[tuple[Any, ...]]:
        raise socket.gaierror("sensitive-resolver-detail")

    _set_dns(monkeypatch, failed_lookup)
    dns_failure = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert dns_failure.error_code == ToolErrorCode.EXECUTION_FAILED
    assert "sensitive-resolver-detail" not in dns_failure.output
    assert not FakeSession.requests

    lookups = 0

    def rebinding(host: str, port: int, **kwargs: Any) -> list[tuple[Any, ...]]:
        nonlocal lookups
        del host, port, kwargs
        lookups += 1
        return _records("93.184.216.34" if lookups == 1 else "127.0.0.1")

    _set_dns(monkeypatch, rebinding)
    FakeSession.responses.append(FakeResponse(302, {"Location": "/second-hop"}, []))
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert lookups == 2
    assert len(FakeSession.requests) == 1


@pytest.mark.asyncio
async def test_resolver_pins_validated_addresses_and_rejects_numeric_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []

    def resolve(host: str, port: int) -> list[tuple[Any, ...]]:
        calls.append((host, port))
        return _records("93.184.216.34")

    from xymphony_tools.http_tool import _PublicAllowlistResolver

    resolver = _PublicAllowlistResolver(frozenset({"api.example"}), resolve)
    result = await resolver.resolve("API.EXAMPLE.", 443)
    assert result[0]["host"] == "93.184.216.34"
    assert calls == [("api.example", 443)]

    _set_dns(monkeypatch, lambda *_args, **_kwargs: _records("127.0.0.1"))
    for numeric_host in ("127.1", "2130706433", "0x7f000001", "0177.0.0.1"):
        tool = _tool(hosts=(numeric_host,))
        response = await ToolExecutor(_registry(tool)).execute(
            _call({"url": f"https://{numeric_host}/"})
        )
        assert response.error_code == ToolErrorCode.VALIDATION_FAILED
        assert not FakeSession.requests

    literal = await ToolExecutor(_registry(_tool(hosts=("127.0.0.1",)))).execute(
        _call({"url": "https://127.0.0.1/"})
    )
    assert literal.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.asyncio
async def test_redirect_destination_is_revalidated_before_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_dns(monkeypatch, _public_getaddrinfo)
    redirect = FakeResponse(302, {"Location": "https://internal.example/secret"}, [])
    FakeSession.responses.append(redirect)
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert len(FakeSession.requests) == 1
    assert redirect.closed


@pytest.mark.asyncio
async def test_safe_redirect_resolves_each_hop_and_caps_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved: list[str] = []

    def getaddrinfo(host: str, port: int, **kwargs: Any) -> list[tuple[Any, ...]]:
        resolved.append(host)
        return _public_getaddrinfo(host, port, **kwargs)

    _set_dns(monkeypatch, getaddrinfo)
    FakeSession.responses.extend(
        [FakeResponse(301, {"Location": "https://api.example/next"}, []), FakeResponse(200)]
    )
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/start"})
    )
    assert result.success
    assert len(FakeSession.requests) == 2
    assert resolved == ["api.example", "api.example"]
    assert FakeSession.responses == []


@pytest.mark.asyncio
async def test_redirect_loops_and_excessive_chains_are_rejected() -> None:
    FakeSession.responses.append(FakeResponse(302, {"Location": "/start"}, []))
    loop = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/start"})
    )
    assert loop.error_code == ToolErrorCode.VALIDATION_FAILED
    assert len(FakeSession.requests) == 1

    for index in range(6):
        FakeSession.responses.append(FakeResponse(302, {"Location": f"/{index + 1}"}, []))
    chain = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/0"})
    )
    assert chain.error_code == ToolErrorCode.VALIDATION_FAILED
    assert len(FakeSession.requests) == 7


@pytest.mark.asyncio
async def test_post_see_other_redirect_switches_to_get_without_body() -> None:
    FakeSession.responses.extend(
        [
            FakeResponse(303, {"Location": "/result"}, []),
            FakeResponse(200),
        ]
    )
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/start", "method": "POST", "body": {"x": 1}})
    )
    assert result.success
    assert [request["method"] for request in FakeSession.requests] == ["POST", "GET"]
    assert FakeSession.requests[1]["data"] is None


@pytest.mark.asyncio
async def test_request_validation_bounds_headers_and_query() -> None:
    duplicate_headers = await ToolExecutor(_registry(_tool())).execute(
        _call(
            {
                "url": "https://api.example/",
                "headers": {"X-Test": "one", "x-test": "two"},
            }
        )
    )
    assert duplicate_headers.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests

    oversized_query = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/", "query": {"q": "x" * 9000}})
    )
    assert oversized_query.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.asyncio
async def test_transport_error_details_and_secrets_are_not_returned_or_logged(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def failing_request(
        self: FakeSession, method: str, url: str, **kwargs: Any
    ) -> FakeResponse:
        await self.connector.resolver.resolve(urlsplit(url).hostname, 443, socket.AF_UNSPEC)
        self.requests.append({"method": method, "url": url, **kwargs})
        raise aiohttp.ClientError("api.example?token=top-secret")

    monkeypatch.setattr(FakeSession, "request", failing_request)
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/private?token=top-secret"})
    )
    assert result.error_code == ToolErrorCode.EXECUTION_FAILED
    assert "top-secret" not in result.output
    assert "api.example?token=top-secret" not in caplog.text


@pytest.mark.asyncio
async def test_cross_origin_allowlisted_redirect_is_rejected() -> None:
    redirect = FakeResponse(302, {"Location": "https://other.example/"}, [])
    FakeSession.responses.append(redirect)
    result = await ToolExecutor(
        _registry(_tool(hosts=("api.example", "other.example")))
    ).execute(_call({"url": "https://api.example/"}))
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert len(FakeSession.requests) == 1
    assert redirect.closed


@pytest.mark.asyncio
async def test_response_size_limits_check_content_length_and_streamed_bytes() -> None:
    known = FakeResponse(200, {"Content-Length": str(DEFAULT_MAX_RESPONSE_BYTES + 1)}, [b"ignored"])
    FakeSession.responses.append(known)
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert result.error_code == ToolErrorCode.EXECUTION_FAILED
    assert not known.content.read
    assert known.closed

    tool = _tool(max_response_bytes=4)
    unknown = FakeResponse(200, {"Content-Type": "text/plain"}, [b"123", b"45"])
    FakeSession.responses.append(unknown)
    result = await ToolExecutor(_registry(tool)).execute(_call({"url": "https://api.example/"}))
    assert result.error_code == ToolErrorCode.EXECUTION_FAILED
    assert unknown.content.read
    assert unknown.released
    assert unknown.closed


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "127.0.0.1"},
        {"Content-Length": "0"},
        {"Transfer-Encoding": "chunked"},
        {"Authorization": "Bearer secret"},
        {"Cookie": "session=secret"},
        {"X-Test": "bad\r\nInjected: yes"},
    ],
)
@pytest.mark.asyncio
async def test_rejects_transport_and_secret_headers(headers: dict[str, str]) -> None:
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/", "headers": headers})
    )
    assert result.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests


@pytest.mark.asyncio
async def test_binary_and_non_utf8_responses_are_base64_encoded() -> None:
    FakeSession.responses.append(
        FakeResponse(200, {"Content-Type": "application/octet-stream"}, [b"\xff\x00"])
    )
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert result.success
    assert result.result == {
        "status_code": 200,
        "headers": {"content-type": "application/octet-stream", "content-length": "2"},
        "body": {"encoding": "base64", "data": "/wA="},
    }
    assert "base64" in result.output
    assert "/wA=" in result.output


@pytest.mark.asyncio
async def test_default_maximum_binary_response_fits_tool_result_contract() -> None:
    FakeSession.responses.append(
        FakeResponse(
            200,
            {"Content-Type": "application/octet-stream"},
            [b"x" * DEFAULT_MAX_RESPONSE_BYTES],
        )
    )
    result = await ToolExecutor(_registry(_tool())).execute(
        _call({"url": "https://api.example/"})
    )
    assert result.success
    assert result.result is not None
    assert len(result.output) <= 1_500_000


@pytest.mark.asyncio
async def test_cancel_during_http_request_closes_session_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def request(self: FakeSession, method: str, url: str, **kwargs: Any) -> FakeResponse:
        await self.connector.resolver.resolve(urlsplit(url).hostname, 443, socket.AF_UNSPEC)
        self.requests.append({"method": method, "url": url, **kwargs})
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()
        raise AssertionError("request should be cancelled")

    monkeypatch.setattr(FakeSession, "request", request)
    executor = ToolExecutor(_registry(_tool(hosts=("93.184.216.34",))), timeout_seconds=10)
    task = asyncio.create_task(
        executor.execute(_call({"url": "https://93.184.216.34/"}))
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned.is_set()
    assert FakeConnector.instances[0].closed


@pytest.mark.asyncio
async def test_timeout_while_streaming_response_closes_response() -> None:
    class BlockingContent:
        def __init__(self) -> None:
            self.started = asyncio.Event()

        async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
            self.started.set()
            await asyncio.Event().wait()
            yield b"never"

    response = FakeResponse(200, {"Content-Type": "text/plain"}, [])
    response.content = BlockingContent()
    FakeSession.responses.append(response)
    result = await ToolExecutor(
        _registry(_tool()), timeout_seconds=0.02
    ).execute(_call({"url": "https://api.example/"}))
    assert response.content.started.is_set()
    assert response.closed
    assert result.error_code == ToolErrorCode.TIMEOUT
    assert FakeConnector.instances[0].closed


@pytest.mark.asyncio
async def test_timeout_during_dns_resolution_never_starts_http_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def delayed_dns(
        _loop: asyncio.BaseEventLoop, _host: str, _port: int, **_kwargs: Any
    ) -> list[tuple[Any, ...]]:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()
        raise AssertionError("DNS request should time out")

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", delayed_dns)
    result = await ToolExecutor(
        _registry(_tool()), timeout_seconds=0.02
    ).execute(_call({"url": "https://api.example/"}))
    assert started.is_set()
    assert cleaned.is_set()
    assert result.error_code == ToolErrorCode.TIMEOUT
    assert not FakeSession.requests
    assert FakeConnector.instances[0].closed


@pytest.mark.asyncio
async def test_cancellation_during_dns_resolution_stops_before_http_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def delayed_dns(
        _loop: asyncio.BaseEventLoop, _host: str, _port: int, **_kwargs: Any
    ) -> list[tuple[Any, ...]]:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()
        raise AssertionError("DNS request should be cancelled")

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", delayed_dns)
    task = asyncio.create_task(
        ToolExecutor(_registry(_tool())).execute(_call({"url": "https://api.example/"}))
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned.is_set()
    assert not FakeSession.requests
    assert FakeConnector.instances[0].closed
    assert not any(
        current.get_name() in {"tool-handler", "tool-cancellation-watch"}
        for current in asyncio.all_tasks()
    )


@pytest.mark.asyncio
async def test_executor_timeout_interrupts_http_request_and_closes_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def request(self: FakeSession, method: str, url: str, **kwargs: Any) -> FakeResponse:
        await self.connector.resolver.resolve(urlsplit(url).hostname, 443, socket.AF_UNSPEC)
        self.requests.append({"method": method, "url": url, **kwargs})
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()
        raise AssertionError("request should time out")

    monkeypatch.setattr(FakeSession, "request", request)
    result = await ToolExecutor(
        _registry(_tool(hosts=("93.184.216.34",))), timeout_seconds=0.02
    ).execute(
        _call({"url": "https://93.184.216.34/"})
    )
    assert started.is_set()
    assert cleaned.is_set()
    assert result.error_code == ToolErrorCode.TIMEOUT
    assert FakeConnector.instances[0].closed


def test_http_tool_requires_explicit_valid_policy() -> None:
    with pytest.raises(ValueError):
        create_http_tool(allowed_hosts=[])
    with pytest.raises(ValueError):
        create_http_tool(allowed_hosts=["api.example"], allowed_ports=[0])
    with pytest.raises(ValueError):
        create_http_tool(allowed_hosts=["api.example"], allowed_ports="443")
    with pytest.raises(ValueError):
        create_http_tool(allowed_hosts=["api.example"], max_response_bytes=0)


@pytest.mark.asyncio
async def test_scoped_http_tool_checks_runtime_organization_and_project() -> None:
    scoped_tool = create_http_tool(
        name="http",
        allowed_hosts=("api.example",),
        organization_id="org-a",
        project_id="project-a",
    )
    executor = ToolExecutor(_registry(scoped_tool))
    denied = await executor.execute(
        _call({"url": "https://api.example/"}),
        context=ToolExecutionContext(organization_id="org-b", project_id="project-a"),
    )
    assert denied.error_code == ToolErrorCode.VALIDATION_FAILED
    assert not FakeSession.requests

    FakeSession.responses.append(FakeResponse())
    allowed = await executor.execute(
        _call({"url": "https://api.example/"}),
        context=ToolExecutionContext(organization_id="org-a", project_id="project-a"),
    )
    assert allowed.success
    assert len(FakeSession.requests) == 1
