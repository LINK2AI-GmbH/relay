import base64
from typing import Annotated, Literal, Self

from pydantic import Base64Bytes, BaseModel, Field, HttpUrl, StringConstraints, ValidationError

MAX_TIMEOUT_SECONDS = 300.0
MAX_ERROR_MESSAGE_LENGTH = 1000

Headers = list[tuple[str, str]]
FailureKind = Literal["unreachable", "timeout", "too_large", "invalid_request", "not_allowed"]


class Request(BaseModel):
    id: str
    method: Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z]+$")]
    url: HttpUrl
    headers: Headers = []
    body: Base64Bytes = b""
    timeout: float = Field(default=MAX_TIMEOUT_SECONDS, gt=0, le=MAX_TIMEOUT_SECONDS)


class Response(BaseModel):
    status: int
    headers: Headers
    body: str


class Failure(BaseModel):
    kind: FailureKind
    message: str


class Result(BaseModel):
    response: Response | None = None
    error: Failure | None = None

    @classmethod
    def answered(cls, status: int, headers: Headers, body: bytes) -> Self:
        encoded = base64.b64encode(body).decode("ascii")
        return cls(response=Response(status=status, headers=headers, body=encoded))

    @classmethod
    def failed(cls, kind: FailureKind, message: str) -> Self:
        return cls(error=Failure(kind=kind, message=message[:MAX_ERROR_MESSAGE_LENGTH]))

    @property
    def outcome(self) -> str:
        return str(self.response.status) if self.response else self.error.kind if self.error else ""


def describe(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
        for problem in error.errors()
    )
