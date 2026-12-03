import asyncio
import logging
import random
import ssl

import httpx
from pydantic import ValidationError

from link2ai_relay import __version__
from link2ai_relay.config import Config
from link2ai_relay.executor import Executor
from link2ai_relay.protocol import Request, Result, describe

logger = logging.getLogger("link2ai_relay")

GATEWAY_TIMEOUT = 30.0
POLL_TIMEOUT = 45.0
INITIAL_BACKOFF = 1.0
MAX_BACKOFF = 30.0


class TokenRejected(Exception):
    pass


class Relay:
    def __init__(self, config: Config, gateway: httpx.AsyncClient, executor: Executor) -> None:
        self._config = config
        self._gateway = gateway
        self._executor = executor
        self._connected: bool | None = None

    async def run(self) -> None:
        rejected = False
        try:
            async with asyncio.TaskGroup() as workers:
                for _ in range(self._config.concurrency):
                    workers.create_task(self._work())
        except* TokenRejected:
            rejected = True
        if rejected:
            raise TokenRejected

    async def _work(self) -> None:
        backoff = INITIAL_BACKOFF
        while True:
            try:
                await self.serve_one()
                backoff = INITIAL_BACKOFF
            except TokenRejected:
                raise
            except Exception as error:
                if self._connected is not False:
                    logger.warning(
                        "Cannot reach the gateway %s (%s), retrying until it answers",
                        self._config.gateway_url,
                        _describe(error),
                    )
                self._connected = False
                await asyncio.sleep(backoff * random.uniform(0.5, 1.0))
                backoff = min(backoff * 2, MAX_BACKOFF)

    async def serve_one(self) -> None:
        if not self._connected:
            name = _check(await self._gateway.get("/v1/relay")).json()["name"]
            if not self._connected:
                logger.info("Connected to %s as relay “%s”", self._config.gateway_url, name)
            self._connected = True
        polled = _check(
            await self._gateway.post(
                "/v1/poll", json={"version": __version__}, timeout=POLL_TIMEOUT
            )
        )
        if polled.status_code == httpx.codes.NO_CONTENT:
            return
        payload = polled.json()
        try:
            result = await self._executor.execute(Request.model_validate(payload))
        except ValidationError as error:
            logger.warning("Refused request %s: %s", payload["id"], describe(error))
            result = Result.failed("invalid_request", f"Malformed request: {describe(error)}")
        answered = await self._gateway.post(
            f"/v1/results/{payload['id']}", json=result.model_dump(exclude_none=True)
        )
        if answered.status_code == httpx.codes.NOT_FOUND:
            logger.warning("The portal stopped waiting for request %s", payload["id"])
        else:
            _check(answered)


def _check(response: httpx.Response) -> httpx.Response:
    if response.status_code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
        raise TokenRejected
    return response.raise_for_status()


def _describe(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    return str(error) or type(error).__name__


def tls_context(config: Config) -> ssl.SSLContext:
    context = httpx.create_ssl_context()
    if config.ca_file is not None:
        context.load_verify_locations(cafile=config.ca_file)
    return context


def gateway_client(config: Config, tls: ssl.SSLContext) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=str(config.gateway_url),
        headers={
            "Authorization": f"Bearer {config.token}",
            "User-Agent": f"link2ai-relay/{__version__}",
        },
        timeout=GATEWAY_TIMEOUT,
        verify=tls,
    )


def target_client(tls: ssl.SSLContext) -> httpx.AsyncClient:
    return httpx.AsyncClient(follow_redirects=False, timeout=None, verify=tls)
