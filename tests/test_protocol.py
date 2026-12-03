import base64
from typing import Any

import pytest
from pydantic import ValidationError

from link2ai_relay.protocol import Request, Result, describe


def payload(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "request-1",
        "method": "post",
        "url": "https://chatbot.internal:8443/v1/chat?session=1",
        "headers": [["Content-Type", "application/json"]],
        "body": base64.b64encode(b"hi").decode(),
        "timeout": 5,
        **overrides,
    }


def test_parses_a_request():
    request = Request.model_validate(payload())

    assert request.id == "request-1"
    assert request.method == "POST"
    assert str(request.url) == "https://chatbot.internal:8443/v1/chat?session=1"
    assert request.headers == [("Content-Type", "application/json")]
    assert request.body == b"hi"
    assert request.timeout == 5


def test_headers_body_and_timeout_are_optional():
    request = Request.model_validate(
        {"id": "r", "method": "GET", "url": "http://chatbot.internal/"}
    )

    assert (request.headers, request.body, request.timeout) == ([], b"", 300)


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "file:///etc/passwd"},
        {"url": "ftp://chatbot.internal/"},
        {"url": "chatbot.internal/v1"},
        {"url": "https://"},
        {"url": "http://[::1"},
        {"url": None},
        {"method": "GET /admin HTTP/1.1\r\nX: y"},
        {"method": ""},
        {"body": "not base64!"},
        {"headers": "nope"},
        {"headers": [["only-a-name"]]},
        {"id": None},
        {"timeout": "soon"},
        {"timeout": 0},
        {"timeout": -1},
        {"timeout": 301},
        {"timeout": float("inf")},
        {"timeout": float("nan")},
    ],
)
def test_rejects_a_malformed_request(overrides: dict[str, Any]):
    with pytest.raises(ValidationError):
        Request.model_validate(payload(**overrides))


def test_a_malformed_request_is_described_without_its_content():
    with pytest.raises(ValidationError) as refusal:
        Request.model_validate(payload(url="ftp://user:hunter2@chatbot.internal/", timeout=900))

    description = describe(refusal.value)
    assert "url:" in description and "timeout:" in description
    assert "hunter2" not in description


def test_results_match_what_the_gateway_expects():
    assert Result.answered(200, [("x-trace", "abc")], b"ok").model_dump(exclude_none=True) == {
        "response": {"status": 200, "headers": [("x-trace", "abc")], "body": "b2s="}
    }
    assert Result.failed("timeout", "too slow").model_dump(exclude_none=True) == {
        "error": {"kind": "timeout", "message": "too slow"}
    }


def test_error_messages_stay_within_the_gateways_limit():
    result = Result.failed("unreachable", "x" * 5000)

    assert result.error is not None and len(result.error.message) == 1000
