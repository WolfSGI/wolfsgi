from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from wsgiref.util import FileWrapper
from kettu.constants import EMPTY_STATUSES
from wolfsgi.core.response import (
    BaseFileResponse, BaseResponse, read_part)
from wolfsgi.wsgi.headers import Headers
from wolfsgi.wsgi.types import WSGICallable, WSGIEnviron, StartResponse


class ClosingBody:
    """A part of a file, that the server closes even if it read nothing."""

    def __init__(self, blocks: Iterable[bytes], close: Callable[[], None]):
        self.blocks = blocks
        self.close = close

    def __iter__(self) -> Iterator[bytes]:
        return iter(self.blocks)


class Response(BaseResponse, WSGICallable):
    """What a view returns. A WSGI server can call it as it is."""

    def close(self) -> None:
        """Close the body, if it is a stream or a file."""
        if hasattr(self.body, "close"):
            self.body.close()

    def __call__(
        self, environ: WSGIEnviron, start_response: StartResponse
    ) -> Iterable[bytes]:
        is_head = environ.get("REQUEST_METHOD") == "HEAD"
        status = f"{self.status.value} {self.status.phrase}"
        headers = list(self.headers.items())
        content = self.get_content()
        if (
            content is not None
            and self.status not in EMPTY_STATUSES
            and "Content-Length" not in self.headers
            # A view for HEAD may not know the body that GET would have.
            and not (is_head and self.body is None)
        ):
            # Without it, a server may have to close the connection.
            headers.append(("content-length", str(len(content))))
        start_response(status, headers)

        if content is None and not is_head:
            # The server closes it, even if the client leaves.
            return self.body
        self.close()
        # A list: some servers send it faster than any other iterable.
        return [] if is_head else [content]


class FileWrapperResponse(BaseFileResponse, Response):
    """A file, that the server may send by itself."""

    def __call__(
        self, environ: WSGIEnviron, start_response: StartResponse
    ) -> Iterable[bytes]:
        method = environ.get("REQUEST_METHOD") or "GET"
        if "HTTP_RANGE" in environ:
            self.select_part(Headers(environ), method)
        # The file comes first: if it is missing, the server can still answer
        # something else.
        headers = list(self.headers.items())
        is_empty = self.status in EMPTY_STATUSES
        if not is_empty and "Content-Length" not in self.headers:
            headers.append(("content-length", str(self.get_size())))
        blocks = None
        if not is_empty and method != "HEAD":
            file = self.body
            if isinstance(file, Path):
                file = file.open("rb")
            if self.part is None:
                # The one of the server is optional.
                file_wrapper = environ.get('wsgi.file_wrapper', FileWrapper)
                blocks = file_wrapper(file, self.block_size)
            else:
                # Not the wrapper: a server may send the file up to its end.
                blocks = ClosingBody(
                    read_part(file, *self.part, self.block_size), file.close)

        start_response(f"{self.status.value} {self.status.phrase}", headers)
        if blocks is None:
            self.close()
            return []
        # As it is: the server recognizes its own wrapper.
        return blocks
