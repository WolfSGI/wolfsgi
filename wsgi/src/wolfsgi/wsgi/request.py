import svcs
import typing as t
import urllib.parse
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from kettu.headers import parse_wsgi_path
from wolfsgi.core import request
from wolfsgi.core.container import RequestContainer
from wolfsgi.core.utils import immutable_cached_property
from wolfsgi.wsgi.headers import Headers
from wolfsgi.wsgi.response import Response


class Binding:
    """The services of a request, while it is answered."""

    __slots__ = ("request", "services")

    def __init__(self, request: "Request", registry: svcs.Registry):
        self.request = request
        self.services = RequestContainer(registry)
        self.services.request = request

    def __enter__(self) -> "Request":
        self.request.services = self.services
        return self.request

    def __exit__(self, *error) -> None:
        try:
            self.services.close(*error)
        finally:
            # Its services are closed, even after an error.
            self.request.services = None


class Request(request.BaseRequest):
    """The request of a WSGI server, read from its environ.

    An application can have its own, given as its `request_cls`::

        class UploadRequest(Request):
            response_cls = MyResponse
            body_parser = BodyParser(parser, max_size=200 * 1024 * 1024)
    """

    response_cls: type[Response] = Response

    # The slot being rendered, then its item if this is one: see `query_slot`.
    slot_path: tuple[str, ...] = ()

    def bind(self, registry: svcs.Registry) -> Binding:
        """Give this request its own services, and close them at the end."""
        return Binding(self, registry)

    @immutable_cached_property
    def headers(self) -> Headers:
        return Headers(self.environ)

    # An empty variable is the same as a missing one: see the PEP 3333.

    @property
    def method(self) -> str:
        return self.environ.get("REQUEST_METHOD") or "GET"

    @property
    def scheme(self) -> str:
        return self.environ.get("wsgi.url_scheme") or "http"

    @property
    def querystring(self) -> str:
        return self.environ.get("QUERY_STRING") or ""

    @property
    def remote_addr(self) -> str:
        return self.environ.get("REMOTE_ADDR") or "127.0.0.1"

    @property
    def body(self) -> t.BinaryIO:
        return self.environ["wsgi.input"]

    @immutable_cached_property
    def path(self) -> str:
        return parse_wsgi_path(self.environ.get("PATH_INFO") or "/")

    @immutable_cached_property
    def root_path(self) -> str:
        return urllib.parse.quote(self.environ.get("SCRIPT_NAME") or "")

    @immutable_cached_property
    def host(self) -> tuple[str, int | None]:
        """Where the request was sent, even without a `Host` header."""
        if self.headers.host is not None:
            return self.headers.host
        port = self.environ.get("SERVER_PORT")
        return self.environ["SERVER_NAME"], int(port) if port else None

    @property
    def body_length(self) -> int | None:
        """How many bytes can be read, or None: up to the end of the body.

        Without a length, some servers never tell the end. Those that do have
        this variable, which is not in the PEP 3333 but widely used.
        """
        terminated = self.environ.get("wsgi.input_terminated", False)
        if self.headers.get("Transfer-Encoding"):
            # It prevails over the length, and only a server can decode it.
            if not terminated:
                raise HTTPError(411)
            return None
        length = self.headers.content_length
        if length is None and not terminated:
            return 0
        return length

    @immutable_cached_property
    def data(self) -> Data:
        if self.content_type is None:
            return Data()
        return self.body_parser.parse(
            self.body, self.content_type, self.body_length)
