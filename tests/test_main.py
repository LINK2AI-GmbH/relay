from pathlib import Path

import pytest

from link2ai_relay import __main__ as entrypoint
from link2ai_relay import __version__
from link2ai_relay.client import TokenRejected


def test_version_flag(capsys: pytest.CaptureFixture[str]):
    with pytest.raises(SystemExit) as exit_info:
        entrypoint.main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"link2ai-relay {__version__}"


def test_missing_required_settings_exit_with_a_message(caplog: pytest.LogCaptureFixture):
    with pytest.raises(SystemExit) as exit_info:
        entrypoint.main([])

    assert exit_info.value.code == 2
    assert "RELAY_TOKEN: Field required" in caplog.text
    assert "RELAY_ALLOWED_TARGETS: Field required" in caplog.text


def test_a_malformed_allowed_target_is_named(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setenv("RELAY_TOKEN", "l2-id-secret")
    monkeypatch.setenv("RELAY_ALLOWED_TARGETS", "https://chatbot.internal")

    with pytest.raises(SystemExit) as exit_info:
        entrypoint.main([])

    assert exit_info.value.code == 2
    assert "RELAY_ALLOWED_TARGETS: “https://chatbot.internal” is not a host:port" in caplog.text


def test_an_invalid_setting_is_named_without_showing_the_token(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setenv("RELAY_TOKEN", "l2-id-topsecret")
    monkeypatch.setenv("RELAY_GATEWAY_URL", "http://relay.example.com")
    monkeypatch.setenv("RELAY_CONCURRENCY", "many")

    with pytest.raises(SystemExit) as exit_info:
        entrypoint.main([])

    assert exit_info.value.code == 2
    assert "RELAY_GATEWAY_URL: must use https" in caplog.text
    assert "RELAY_CONCURRENCY:" in caplog.text
    assert "topsecret" not in caplog.text


def test_an_unreadable_ca_file_exits_with_a_message(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, tmp_path: Path
):
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("not a certificate")
    monkeypatch.setenv("RELAY_TOKEN", "l2-id-secret")
    monkeypatch.setenv("RELAY_ALLOWED_TARGETS", "chatbot.internal:8443")
    monkeypatch.setenv("RELAY_CA_FILE", str(ca_file))

    with pytest.raises(SystemExit) as exit_info:
        entrypoint.main([])

    assert exit_info.value.code == 2
    assert "RELAY_CA_FILE" in caplog.text


def test_a_rejected_token_exits_with_its_own_code(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    async def rejected(*args: object) -> None:
        raise TokenRejected

    monkeypatch.setenv("RELAY_TOKEN", "l2-id-secret")
    monkeypatch.setenv("RELAY_ALLOWED_TARGETS", "chatbot.internal:8443")
    monkeypatch.setattr(entrypoint, "serve", rejected)
    monkeypatch.setattr(entrypoint.signal, "signal", lambda *args: None)

    with pytest.raises(SystemExit) as exit_info:
        entrypoint.main([])

    assert exit_info.value.code == 3
    assert "rejected the relay token" in caplog.text
