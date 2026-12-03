import argparse
import asyncio
import logging
import signal
import ssl
import sys

from pydantic import ValidationError

from link2ai_relay import __version__
from link2ai_relay.client import Relay, TokenRejected, gateway_client, target_client, tls_context
from link2ai_relay.config import Config
from link2ai_relay.executor import Executor

logger = logging.getLogger("link2ai_relay")

EXIT_CONFIG_ERROR = 2
EXIT_TOKEN_REJECTED = 3


async def serve(config: Config, tls: ssl.SSLContext) -> None:
    async with gateway_client(config, tls) as gateway, target_client(tls) as targets:
        await Relay(config, gateway, Executor(targets, config.allowed_targets)).run()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="link2ai-relay",
        description="Calls an application inside your network on behalf of the LINK2AI portal.",
        epilog="Configured through RELAY_ environment variables, see the README.",
    )
    parser.add_argument("--version", action="version", version=f"link2ai-relay {__version__}")
    parser.parse_args(argv)

    logging.basicConfig(
        stream=sys.stdout, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        config = Config()  # pyright: ignore[reportCallIssue]
        tls = tls_context(config)
    except ValidationError as error:
        for problem in error.errors():
            message = problem["msg"].removeprefix("Value error, ")
            logger.error("RELAY_%s: %s", str(problem["loc"][0]).upper(), message)
        raise SystemExit(EXIT_CONFIG_ERROR) from None
    except (OSError, ssl.SSLError) as error:
        logger.error("RELAY_CA_FILE: cannot load the certificates: %s", error)
        raise SystemExit(EXIT_CONFIG_ERROR) from None

    logger.info(
        "link2ai-relay %s starting, gateway %s, allowed targets %s",
        __version__,
        config.gateway_url,
        ", ".join(sorted(config.allowed_targets)),
    )
    signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))
    try:
        asyncio.run(serve(config, tls))
    except TokenRejected:
        logger.error(
            "The gateway rejected the relay token. Check RELAY_TOKEN, or create a new relay "
            "in the portal if this one was deleted."
        )
        raise SystemExit(EXIT_TOKEN_REJECTED) from None
    except KeyboardInterrupt:
        logger.info("Stopped")


if __name__ == "__main__":
    main()
