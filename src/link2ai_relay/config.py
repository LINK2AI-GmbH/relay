import re
from typing import Annotated

from pydantic import Field, FilePath, HttpUrl, PositiveInt, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
_TARGET = re.compile(r"([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\]):\d{1,5}")


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RELAY_", env_ignore_empty=True, str_strip_whitespace=True, frozen=True
    )

    token: str
    allowed_targets: Annotated[frozenset[str], NoDecode] = Field(min_length=1)
    gateway_url: HttpUrl = HttpUrl("https://relay.link2.ai")
    ca_file: FilePath | None = None
    concurrency: PositiveInt = 4

    @field_validator("gateway_url")
    @classmethod
    def _encrypted(cls, url: HttpUrl) -> HttpUrl:
        if url.scheme == "http" and url.host not in LOOPBACK_HOSTS:
            raise ValueError("must use https, or the relay token is sent unencrypted")
        return url

    @field_validator("allowed_targets", mode="before")
    @classmethod
    def _separated(cls, value: object) -> object:
        if isinstance(value, str):
            return [entry.strip() for entry in value.split(",") if entry.strip()]
        return value

    @field_validator("allowed_targets")
    @classmethod
    def _normalized(cls, targets: frozenset[str]) -> frozenset[str]:
        return frozenset(_normalize(target) for target in targets)


def _normalize(target: str) -> str:
    try:
        if not _TARGET.fullmatch(target):
            raise ValueError
        url = HttpUrl(f"http://{target}")
    except ValueError:
        raise ValueError(
            f"“{target}” is not a host:port such as chatbot.internal.example.com:8443"
        ) from None
    return f"{url.host}:{url.port}"
