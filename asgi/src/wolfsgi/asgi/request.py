import asyncio
import svcs
import typing as t
import urllib.parse
from collections.abc import AsyncIterator
from kettu.datastructures import Data
from kettu.headers import parse_wsgi_path
from kettu.request import RequestHeaders, merge_headers
from svcs.exceptions import ServiceNotFoundError
from wolfsgi.core.request import NONE_PROVIDED, BaseRequest
from wolfsgi.core.utils import immutable_cached_property
from wolfsgi.asgi.container import RequestContainer
from wolfsgi.asgi.parsers import parse_body
from wolfsgi.asgi.response import Response
from wolfsgi.asgi.session import RequestSession
from wolfsgi.asgi.types import Receive, Scope


class ClientDisconnected(Exception):
    """The client left before the end of its request: no one to answer to."""


def split_root(scope: Scope) -> tuple[str, str]:
    """The `root_path`, and what follows it in the path.

    An ASGI server leaves the `root_path` at the start of the path.
    """
    root, path = scope.get("root_path", ""), scope["path"]
    if root and (path == root or path.startswith(f"{root}/")):
        path = path.removeprefix(root)
    return root, path


def normalize_path(path: str) -> str:
    """The path as kettu normalizes it, which expects it from a WSGI server."""
    return parse_wsgi_path(path.encode().decode("latin-1"))


class Headers(RequestHeaders):

    __slots__ = ("merged",)

    def __init__(self, scope: Scope):
        super().__init__()
        self.merged = merge_headers(
            (name.decode("latin-1"), value.decode("latin-1"))
            for name, value in scope["headers"])

    def get_raw(self, name: str) -> str | None:
        return self.merged.get(name.lower())

    def get(self, name: str, default: t.Any = None) -> str | t.Any:
        """Any header, as it was received. An empty one is a missing one."""
        return self.get_raw(name) or default


class Binding:
    """The services of a request, while it is answered."""

    def __init__(self, request: "Request", registry: svcs.Registry):
        self.request = request
        self.services = RequestContainer(registry)
        self.services.request = request

    async def __aenter__(self) -> "Request":
        self.request.services = self.services
        return self.request

    async def __aexit__(self, *error) -> None:
        try:
            await self.services.aclose(*error)
        finally:
            self.request.services = None


class Request(BaseRequest):
    """The request of wolf, read from an ASGI scope.

    The scope is its `environ`. A sync view uses it as with WSGI: its thread
    waits for what is async. An async view has `aget`, for the services that
    are async and for the `Data`::

        data = await request.aget(Data)
    """

    response_cls: type[Response] = Response

    def __init__(self, scope: Scope, receive: Receive):
        # A copy: that of the server must not be changed.
        super().__init__(dict(scope))
        self.receive = receive
        self.loop = asyncio.get_running_loop()
        self._data: Data | None = None

    def bind(self, registry: svcs.Registry) -> "Binding":
        """Give this request its own services, and close them at the end::

            async with request.bind(app.services):
                ...
        """
        return Binding(self, registry)

    def wait_for(self, coroutine):
        """For the sync views: run it in the loop, and wait in the thread."""
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result()

    def get(self, cls, *, default=NONE_PROVIDED):
        if (
            asyncio._get_running_loop() is None
            and self.services is not None
            and self.services.needs_loop(cls)
        ):
            return self.wait_for(self.aget(cls, default=default))
        return super().get(cls, default=default)

    async def aget(self, cls, *, default=NONE_PROVIDED):
        """The same as `get`, for any service: async or not."""
        if self.services is None:
            return self.get(cls)  # It tells what is wrong.
        if cls is Data:
            await self.load_data()
        try:
            service = await self.services.aget(cls)
        except ServiceNotFoundError:
            if default is NONE_PROVIDED:
                raise
            return default
        if isinstance(service, RequestSession):
            await service.load()
        return service

    @immutable_cached_property
    def headers(self) -> Headers:
        return Headers(self.environ)

    @property
    def method(self) -> str:
        # The handshake of a WebSocket is a GET, that the server doesn't tell.
        return self.environ.get("method", "GET")

    @property
    def scheme(self) -> str:
        scheme = self.environ.get("scheme", "http")
        # The URLs of a page are the same, whatever asked for them.
        return {"ws": "http", "wss": "https"}.get(scheme, scheme)

    @property
    def querystring(self) -> str:
        return self.environ["query_string"].decode("latin-1")

    @property
    def remote_addr(self) -> str:
        client = self.environ.get("client")
        return client[0] if client else "127.0.0.1"

    @immutable_cached_property
    def path(self) -> str:
        _, path = split_root(self.environ)
        return normalize_path(path)

    @immutable_cached_property
    def root_path(self) -> str:
        return urllib.parse.quote(self.environ.get("root_path", ""))

    @immutable_cached_property
    def host(self) -> tuple[str, int | None]:
        if self.headers.host is not None:
            return self.headers.host
        return tuple(self.environ.get("server") or ("localhost", None))

    @property
    def body_length(self) -> int | None:
        return self.headers.content_length

    @property
    async def body(self) -> AsyncIterator[bytes]:
        """The body as it is received. It can only be read once."""
        more = True
        while more:
            message = await self.receive()
            if message["type"] == "http.disconnect":
                raise ClientDisconnected()
            more = message.get("more_body", False)
            if chunk := message.get("body"):
                yield chunk

    async def load_data(self) -> Data:
        if self._data is None:
            if self.content_type is None:
                self._data = Data()
            else:
                self._data = await parse_body(
                    self.body_parser, self.body,
                    self.content_type, self.body_length)
        return self._data

    @property
    def data(self) -> Data:
        """For the sync views, whose thread can wait for the body.

        In the event loop, waiting would freeze the whole server.
        """
        if self._data is None:
            if asyncio._get_running_loop() is not None:
                raise RuntimeError("Use `await request.aget(Data)`.")
            self.wait_for(self.load_data())
        return self._data
