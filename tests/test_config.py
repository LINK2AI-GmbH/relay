from pathlib import Path

import pytest
from pydantic import ValidationError

from link2ai_relay.config import Config


def load(monkeypatch: pytest.MonkeyPatch, **env: str) -> Config:
    defaults = {"RELAY_TOKEN": "l2-id-secret", "RELAY_ALLOWED_TARGETS": "chatbot.internal:8443"}
    for name, value in {**defaults, **env}.items():
        monkeypatch.setenv(name, value)
    return Config()  # pyright: ignore[reportCallIssue]


def test_defaults(monkeypatch: pytest.MonkeyPatch):
    config = load(monkeypatch)

    assert str(config.gateway_url) == "https://relay.link2.ai/"
    assert config.token == "l2-id-secret"
    assert config.allowed_targets == {"chatbot.internal:8443"}
    assert config.concurrency == 4
    assert config.ca_file is None


def test_accepts_a_ca_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("")

    assert load(monkeypatch, RELAY_CA_FILE=str(ca_file)).ca_file == ca_file


@pytest.mark.parametrize(
    "url",
    ["https://relay.example.com/", "http://localhost:8004/", "http://127.0.0.1:8004/"],
)
def test_accepts_an_encrypted_or_local_gateway(monkeypatch: pytest.MonkeyPatch, url: str):
    assert str(load(monkeypatch, RELAY_GATEWAY_URL=url).gateway_url) == url


def test_allowed_targets_are_separated_by_commas_and_normalized(monkeypatch: pytest.MonkeyPatch):
    config = load(
        monkeypatch,
        RELAY_ALLOWED_TARGETS=" Chatbot.Internal:8443, 10.20.5.17:80 ,[0:0:0:0:0:0:0:1]:8080,",
    )

    assert config.allowed_targets == {"chatbot.internal:8443", "10.20.5.17:80", "[::1]:8080"}


def test_empty_settings_mean_their_defaults(monkeypatch: pytest.MonkeyPatch):
    config = load(monkeypatch, RELAY_GATEWAY_URL="", RELAY_CA_FILE="", RELAY_CONCURRENCY="")

    assert str(config.gateway_url) == "https://relay.link2.ai/"
    assert config.ca_file is None
    assert config.concurrency == 4


def test_the_token_is_read_without_surrounding_whitespace(monkeypatch: pytest.MonkeyPatch):
    assert load(monkeypatch, RELAY_TOKEN="  l2-id-secret\n").token == "l2-id-secret"


@pytest.mark.parametrize(
    ("env", "setting"),
    [
        ({"RELAY_TOKEN": ""}, "token"),
        ({"RELAY_ALLOWED_TARGETS": ""}, "allowed_targets"),
        ({"RELAY_ALLOWED_TARGETS": " , "}, "allowed_targets"),
        ({"RELAY_ALLOWED_TARGETS": "chatbot.internal"}, "allowed_targets"),
        ({"RELAY_ALLOWED_TARGETS": "https://chatbot.internal:8443"}, "allowed_targets"),
        ({"RELAY_ALLOWED_TARGETS": "chatbot.internal:8443/v1"}, "allowed_targets"),
        ({"RELAY_ALLOWED_TARGETS": "chatbot.internal:99999"}, "allowed_targets"),
        ({"RELAY_ALLOWED_TARGETS": "*:443"}, "allowed_targets"),
        ({"RELAY_GATEWAY_URL": "http://relay.example.com"}, "gateway_url"),
        ({"RELAY_GATEWAY_URL": "relay.example.com"}, "gateway_url"),
        ({"RELAY_GATEWAY_URL": "ftp://relay.example.com"}, "gateway_url"),
        ({"RELAY_CA_FILE": "/nonexistent/ca.pem"}, "ca_file"),
        ({"RELAY_CONCURRENCY": "0"}, "concurrency"),
        ({"RELAY_CONCURRENCY": "many"}, "concurrency"),
    ],
)
def test_rejects_invalid_settings(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], setting: str
):
    with pytest.raises(ValidationError) as refusal:
        load(monkeypatch, **env)

    assert [problem["loc"] for problem in refusal.value.errors()] == [(setting,)]
