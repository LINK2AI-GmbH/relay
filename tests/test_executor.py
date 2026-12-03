import asyncio
import base64
import gzip
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from link2ai_relay.executor import Executor
from link2ai_relay.protocol import Failure, Request, Response, Result

Handler = Callable[[httpx.Request], httpx.Response]
ALLOWED_TARGETS = frozenset({"chatbot.internal:8443"})


def make_executor(handler: Any, max_response_bytes: int = 1024) -> Executor:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Executor(client, ALLOWED_TARGETS, max_response_bytes)


def make_request(**overrides: Any) -> Request:
    return Request.model_validate(
        {
            "id": "request-1",
            "method": "POST",
            "url": "https://chatbot.internal:8443/v1/chat?session=1",
            "headers": [["Authorization", "Bearer app-key"], ["Content-Type", "application/json"]],
            "body": base64.b64encode(b'{"message": "hi"}').decode(),
            "timeout": 5,
            **overrides,
        }
    )


def response_of(result: Result) -> Response:
    assert result.response is not None
    return result.response


def error_of(result: Result) -> Failure:
    assert result.error is not None
    return result.error


@pytest.mark.asyncio
async def test_forwards_the_request_and_returns_the_response():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"reply": "hello"}, headers={"X-Trace": "abc"})

    result = await make_executor(handler).execute(make_request())

    [request] = seen
    assert request.method == "POST"
    assert str(request.url) == "https://chatbot.internal:8443/v1/chat?session=1"
    assert request.headers["authorization"] == "Bearer app-key"
    assert request.content == b'{"message": "hi"}'
    assert response_of(result).status == 201
    assert ("x-trace", "abc") in response_of(result).headers
    assert base64.b64decode(response_of(result).body) == b'{"reply":"hello"}'


@pytest.mark.asyncio
async def test_replaces_connection_level_request_headers():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    headers = [
        ["Host", "portal.example"],
        ["Content-Length", "999"],
        ["Proxy-Authorization", "Basic portal-proxy"],
        ["Keep-Alive", "timeout=5"],
        ["X-Custom", "kept"],
    ]
    await make_executor(handler).execute(make_request(headers=headers))

    [request] = seen
    assert request.headers["host"] == "chatbot.internal:8443"
    assert request.headers["content-length"] == str(len(b'{"message": "hi"}'))
    assert request.headers["x-custom"] == "kept"
    assert "proxy-authorization" not in request.headers
    assert "keep-alive" not in request.headers


@pytest.mark.asyncio
async def test_returns_compressed_responses_decoded():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=gzip.compress(b"plain text"), headers={"Content-Encoding": "gzip"}
        )

    result = await make_executor(handler).execute(make_request())

    assert base64.b64decode(response_of(result).body) == b"plain text"
    header_names = {name for name, _ in response_of(result).headers}
    assert header_names.isdisjoint({"content-encoding", "content-length"})


@pytest.mark.asyncio
async def test_does_not_follow_redirects():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"Location": "https://other.internal/secret"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)
    result = await Executor(client, ALLOWED_TARGETS, 1024).execute(make_request())

    assert calls == 1
    assert response_of(result).status == 302


@pytest.mark.parametrize(
    "url",
    [
        "https://other.internal:8443/v1/chat",
        "https://chatbot.internal/v1/chat",
        "http://chatbot.internal/v1/chat",
        "http://169.254.169.254/latest/meta-data/",
    ],
)
@pytest.mark.asyncio
async def test_refuses_a_target_that_is_not_allowed(url: str):
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200)

    result = await make_executor(handler).execute(make_request(url=url))

    assert calls == 0
    assert error_of(result).kind == "not_allowed"
    assert "RELAY_ALLOWED_TARGETS" in error_of(result).message


@pytest.mark.asyncio
async def test_an_allowed_target_is_matched_whatever_its_case_or_scheme():
    executor = make_executor(lambda request: httpx.Response(200))

    result = await executor.execute(make_request(url="http://CHATBOT.internal:8443/"))

    assert response_of(result).status == 200


@pytest.mark.asyncio
async def test_rejects_responses_over_the_size_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 65)

    result = await make_executor(handler, max_response_bytes=64).execute(make_request())

    assert error_of(result).kind == "too_large"


@pytest.mark.asyncio
async def test_a_compressed_response_is_measured_decompressed():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=gzip.compress(b"x" * 100_000), headers={"Content-Encoding": "gzip"}
        )

    result = await make_executor(handler, max_response_bytes=1024).execute(make_request())

    assert error_of(result).kind == "too_large"


@pytest.mark.asyncio
async def test_reports_an_unreachable_application():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    result = await make_executor(handler).execute(make_request())

    assert error_of(result).kind == "unreachable"
    assert "chatbot.internal:8443" in error_of(result).message


@pytest.mark.asyncio
async def test_reports_a_refusal_by_a_proxy():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ProxyError("403 Forbidden")

    result = await make_executor(handler).execute(make_request())

    assert error_of(result).kind == "unreachable"
    assert "proxy refused chatbot.internal:8443" in error_of(result).message


@pytest.mark.parametrize("error", [httpx.InvalidURL("bad"), ValueError("bad"), RuntimeError()])
@pytest.mark.asyncio
async def test_an_unexpected_failure_is_reported_instead_of_raised(error: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    result = await make_executor(handler).execute(make_request())

    assert error_of(result).kind == "unreachable"


@pytest.mark.asyncio
async def test_reports_a_timeout():
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    result = await make_executor(handler).execute(make_request(timeout=0.05))

    assert error_of(result).kind == "timeout"


@pytest.mark.asyncio
async def test_the_audit_log_leaves_out_query_string_and_credentials(
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level("INFO", logger="link2ai_relay")
    request = make_request(url="https://user:hunter2@chatbot.internal:8443/v1/chat?session=1")

    await make_executor(lambda request: httpx.Response(200)).execute(request)

    assert "POST https://chatbot.internal:8443/v1/chat -> 200" in caplog.text
    assert "request request-1" in caplog.text
    assert "session=1" not in caplog.text
    assert "hunter2" not in caplog.text
