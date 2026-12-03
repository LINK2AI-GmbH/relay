import asyncio
import ssl
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import trustme

from link2ai_relay.client import target_client, tls_context
from link2ai_relay.config import Config
from link2ai_relay.executor import Executor
from link2ai_relay.protocol import Request, Result

RESPONSE = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"


@pytest.fixture(scope="module")
def private_ca() -> trustme.CA:
    return trustme.CA()


@pytest_asyncio.fixture
async def internal_application(private_ca: trustme.CA) -> AsyncIterator[str]:
    server_tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    private_ca.issue_cert("localhost").configure_cert(server_tls)

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(RESPONSE)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "localhost", 0, ssl=server_tls)
    port = server.sockets[0].getsockname()[1]
    async with server:
        yield f"https://localhost:{port}/health"


async def call(url: str, ca_file: Path | None = None) -> Result:
    target = httpx.URL(url)
    config = Config(
        token="t", allowed_targets=frozenset({f"{target.host}:{target.port}"}), ca_file=ca_file
    )
    async with target_client(tls_context(config)) as client:
        request = Request.model_validate({"id": "r", "method": "GET", "url": url, "timeout": 5})
        return await Executor(client, config.allowed_targets).execute(request)


@pytest.mark.asyncio
async def test_an_application_with_a_private_ca_is_refused_by_default(internal_application: str):
    result = await call(internal_application)

    assert result.error is not None
    assert result.error.kind == "unreachable"
    assert "certificate verify failed" in result.error.message


@pytest.mark.asyncio
async def test_an_application_with_a_private_ca_is_reached_with_its_ca_file(
    internal_application: str, private_ca: trustme.CA, tmp_path: Path
):
    ca_file = tmp_path / "ca.pem"
    private_ca.cert_pem.write_to_path(ca_file)

    result = await call(internal_application, ca_file)

    assert result.response is not None and result.response.status == 200
