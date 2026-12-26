from http import HTTPStatus
from kettu.constants import EMPTY_STATUSES
from kettu.response import ResponseHeaders
from kettu.types import HTTPCode
from wolfsgi.core.response import (
    BaseFileResponse, BaseResponse, HeadersT)


class Response(BaseResponse):
    """The one of wolf, whose errors are in JSON instead of a plain text."""

    @classmethod
    def error(
            cls,
            status: HTTPCode,
            body: str | bytes | None = None,
            *,
            headers: HeadersT | None = None,
            **members
    ) -> "Response":
        """Describe an error, as the RFC 9457 defines it::

            Response.error(422, "It is not valid.", fields=["name"])

            {"status": 422, "title": "Unprocessable Content",
             "detail": "It is not valid.", "fields": ["name"]}

        A body that has its own Content-Type is sent as it is.
        """
        status = HTTPStatus(status)
        if (
            status in EMPTY_STATUSES
            or "Content-Type" in ResponseHeaders(headers or ())
        ):
            return super().error(status, body, headers=headers)

        if body is None:
            body = status.description
        elif isinstance(body, bytes):
            body = body.decode(errors="replace")
        content = {"status": status.value, "title": status.phrase}
        if body:
            content["detail"] = body
        answer = cls.json(
            {**content, **members}, status=status, headers=headers)
        answer.headers["Content-Type"] = "application/problem+json"
        return answer


class FileWrapperResponse(BaseFileResponse, Response):
    """A file, or the part of it that the client asks for."""
