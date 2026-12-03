import asyncio
import logging
import time

import httpx

from link2ai_relay.protocol import Request, Result

logger = logging.getLogger("link2ai_relay")

MAX_RESPONSE_BYTES = 10 * 1024 * 1024

_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "proxy-connection",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
_DROPPED_REQUEST_HEADERS = _HOP_BY_HOP_HEADERS | {"host", "content-length", "accept-encoding"}
_DROPPED_RESPONSE_HEADERS = _HOP_BY_HOP_HEADERS | {"content-encoding", "content-length"}


class Executor:
    def __init__(
        self,
        client: httpx.AsyncClient,
        allowed_targets: frozenset[str],
        max_response_bytes: int = MAX_RESPONSE_BYTES,
    ) -> None:
        self._client = client
        self._allowed_targets = allowed_targets
        self._max_response_bytes = max_response_bytes

    async def execute(self, request: Request) -> Result:
        url = request.url
        target = f"{url.host}:{url.port}"
        started = time.perf_counter()
        if target not in self._allowed_targets:
            result = Result.failed(
                "not_allowed",
                f"The relay is not allowed to call {target}. Add it to the relay's "
                f"RELAY_ALLOWED_TARGETS and restart the relay.",
            )
        else:
            try:
                async with asyncio.timeout(request.timeout):
                    result = await self._send(request)
            except TimeoutError:
                result = Result.failed(
                    "timeout", f"No response from {target} within {request.timeout:g} seconds"
                )
            except httpx.ProxyError as error:
                result = Result.failed(
                    "unreachable", f"The relay's proxy refused {target}: {error}"
                )
            except Exception as error:
                result = Result.failed(
                    "unreachable", f"The relay could not reach {target}: {error!r}"
                )

        logger.info(
            "%s %s://%s%s -> %s (%d ms, request %s)",
            request.method,
            url.scheme,
            target,
            url.path,
            result.outcome,
            round((time.perf_counter() - started) * 1000),
            request.id,
        )
        return result

    async def _send(self, request: Request) -> Result:
        headers = [
            (name, value)
            for name, value in request.headers
            if name.lower() not in _DROPPED_REQUEST_HEADERS
        ]
        async with self._client.stream(
            request.method, str(request.url), headers=headers, content=request.body
        ) as response:
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > self._max_response_bytes:
                    return Result.failed(
                        "too_large",
                        f"The response exceeds the relay's limit of "
                        f"{self._max_response_bytes} bytes",
                    )
            return Result.answered(
                response.status_code,
                [
                    (name, value)
                    for name, value in response.headers.multi_items()
                    if name.lower() not in _DROPPED_RESPONSE_HEADERS
                ],
                body,
            )
