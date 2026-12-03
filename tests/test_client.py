import asyncio
import base64
import json
from typing import Any

import httpx
import pytest
from pydantic import HttpUrl

from link2ai_relay import client as client_module
from link2ai_relay.client import Relay, TokenRejected, gateway_client, tls_context
from link2ai_relay.config import Config
from link2ai_relay.executor import Executor

CONFIG = Config(
    gateway_url=HttpUrl("https://gateway.test"),
    token="l2-id-secret",
    allowed_targets=frozenset({"chatbot.internal:443"}),
    concurrency=2,
)
REQUEST = {
    "id": "request-1",
    "method": "GET",
    "url": "https://chatbot.internal/health",
    "headers": [],
    "body": "",
    "timeout": 5,
}


class Gateway:
    def __init__(self, *polls: httpx.Response, result: httpx.Response | None = None) -> None:
        self.polls = list(polls)
        self.result = result or httpx.Response(204)
        self.identity = httpx.Response(200, json={"name": "Office"})
        self.posted: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/relay":
            return self.identity
        if request.url.path == "/v1/poll":
            if self.polls:
                return self.polls.pop(0)
            await asyncio.sleep(3600)
        self.posted.append((request.url.path, json.loads(request.content)))
        return self.result


def make_relay(gateway: Gateway) -> Relay:
    return Relay(
        CONFIG,
        httpx.AsyncClient(base_url="https://gateway.test", transport=httpx.MockTransport(gateway)),
        Executor(
            httpx.AsyncClient(
                transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"ok"))
            ),
            CONFIG.allowed_targets,
        ),
    )


async def run_briefly(relay: Relay, seconds: float = 0.2) -> None:
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(relay.run(), seconds)


@pytest.fixture(autouse=True)
def short_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module, "INITIAL_BACKOFF", 0.01)
    monkeypatch.setattr(client_module, "MAX_BACKOFF", 0.02)


@pytest.mark.asyncio
async def test_executes_a_polled_request_and_posts_the_result():
    gateway = Gateway(httpx.Response(200, json=REQUEST))

    await make_relay(gateway).serve_one()

    [(path, result)] = gateway.posted
    assert path == "/v1/results/request-1"
    assert result["response"]["status"] == 200
    assert base64.b64decode(result["response"]["body"]) == b"ok"
    assert "error" not in result


@pytest.mark.asyncio
async def test_an_empty_poll_posts_nothing():
    gateway = Gateway(httpx.Response(204))

    await make_relay(gateway).serve_one()

    assert gateway.posted == []


@pytest.mark.asyncio
async def test_a_malformed_request_is_answered_with_an_error():
    gateway = Gateway(httpx.Response(200, json={**REQUEST, "url": "file:///etc/passwd"}))

    await make_relay(gateway).serve_one()

    [(_, result)] = gateway.posted
    assert result["error"]["kind"] == "invalid_request"


@pytest.mark.asyncio
async def test_a_result_the_portal_stopped_waiting_for_is_not_an_error():
    gateway = Gateway(httpx.Response(200, json=REQUEST), result=httpx.Response(404))

    await make_relay(gateway).serve_one()


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, content=b"<html>Sign in to the proxy</html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"method": "GET"}),
        httpx.Response(502),
    ],
)
@pytest.mark.asyncio
async def test_a_bad_answer_from_the_gateway_does_not_stop_the_relay(answer: httpx.Response):
    gateway = Gateway(answer, httpx.Response(200, json=REQUEST))

    await run_briefly(make_relay(gateway))

    assert [path for path, _ in gateway.posted] == ["/v1/results/request-1"]


@pytest.mark.asyncio
async def test_connection_changes_are_logged_once(caplog: pytest.LogCaptureFixture):
    caplog.set_level("INFO", logger="link2ai_relay")
    gateway = Gateway()
    gateway.identity = httpx.Response(502)
    relay = make_relay(gateway)

    running = asyncio.create_task(relay.run())
    await asyncio.sleep(0.2)
    gateway.identity = httpx.Response(200, json={"name": "Office"})
    await asyncio.sleep(0.2)
    running.cancel()

    assert caplog.text.count("Cannot reach the gateway https://gateway.test/ (HTTP 502)") == 1
    assert caplog.text.count("Connected to https://gateway.test/ as relay “Office”") == 1


@pytest.mark.asyncio
async def test_a_rejected_token_stops_the_relay():
    gateway = Gateway()
    gateway.identity = httpx.Response(401)

    with pytest.raises(TokenRejected):
        await asyncio.wait_for(make_relay(gateway).run(), 2)


@pytest.mark.asyncio
async def test_a_token_revoked_while_running_stops_the_relay():
    gateway = Gateway(httpx.Response(204), httpx.Response(401))

    with pytest.raises(TokenRejected):
        await asyncio.wait_for(make_relay(gateway).run(), 2)


@pytest.mark.asyncio
async def test_the_gateway_client_authenticates_with_the_token():
    async with gateway_client(CONFIG, tls_context(CONFIG)) as gateway:
        assert gateway.headers["Authorization"] == "Bearer l2-id-secret"
        assert gateway.headers["User-Agent"].startswith("link2ai-relay/")
