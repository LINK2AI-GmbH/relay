FROM python:3.14-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /bin/

ENV UV_PROJECT_ENVIRONMENT=/opt/relay \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /src
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY LICENSE README.md ./
COPY src src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.14-slim

LABEL org.opencontainers.image.title="LINK2AI relay" \
      org.opencontainers.image.description="Runs inside a private network and calls an application there on behalf of the LINK2AI portal" \
      org.opencontainers.image.source="https://github.com/LINK2AI-GmbH/relay" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=builder /opt/relay /opt/relay

USER 10001
ENTRYPOINT ["/opt/relay/bin/link2ai-relay"]
