import sys
import structlog
from dataclasses import dataclass, field
from traceback import format_exception
from wolfsgi.core.application import BaseApplication
from wolfsgi.core.errors import DEFAULTS, ERROR_HEADERS
from wolfsgi.core.request import register_request_services
from wolfsgi.asgi.lifespan import serve_lifespan
from wolfsgi.asgi.nodes import Mapping
from wolfsgi.asgi.request import ClientDisconnected, Request
from wolfsgi.asgi.response import Response
from wolfsgi.asgi.routing import RouteResolver
from wolfsgi.asgi.threads import as_async
from wolfsgi.asgi.types import Receive, Scope, Send
from wolfsgi.asgi.websocket import send_answer


logger = structlog.get_logger("wolfsgi.asgi.application")


def directly(receiver):
    """The sync receivers of a signal run in the loop: they have to be fast."""
    async def call(*args, **kwargs):
        return receiver(*args, **kwargs)
    return call


@dataclass(kw_only=True, repr=False, eq=False)
class Application(BaseApplication):
    """An application of wolf, called by an ASGI server.

    The services, the events, the error handlers, `use` and `endpoint` are
    those of wolf. The middlewares are async::

        def middleware(handler):
            async def wrapped(request):
                return await handler(request)
            return wrapped
    """
    resolver: RouteResolver = field(default_factory=RouteResolver)
    request_cls: type[Request] = Request
    sinks: Mapping = field(default_factory=Mapping)

    def __post_init__(self):
        super().__post_init__()
        self.services.register_value(Application, self)
        register_request_services(self.services, Request)

    async def announce(self, signal, **kwargs):
        await signal.send_async(self, _sync_wrapper=directly, **kwargs)

    async def announce_error(self, error: Exception) -> None:
        # The traceback was shown while the services were open: see `resolve`.
        logger.critical(error, exc_info=False)
        await self.announce(
            self.events.lifecycle.on_error, exc_info=sys.exc_info())

    async def handle_error(
            self, request: Request, error: Exception) -> Response:
        """The one of wolf, for handlers that are async or not.

        A sync handler runs in a thread, as a view does.
        """
        handler = self.errors.find(error)
        if self.find_handler(error) is None:
            await self.announce_error(error)
            handler = self.errors.unexpected
        try:
            if handler is not None:
                return await as_async(handler)(request, error)
            if (default := DEFAULTS.find(error)) is not None:
                # Those of wolf don't block: a thread would only be slower.
                return default(request, error)
            return request.response_cls.error(500)
        except Exception as err:
            # As a text: the services that the handler had are closed.
            logger.critical(
                "An error handler failed.",
                exception="".join(format_exception(err)).rstrip())
            await self.announce(
                self.events.lifecycle.on_error, exc_info=sys.exc_info())
            return Response.error(500)

    async def resolve(self, request: Request) -> Response:
        await self.announce(self.events.lifecycle.on_request, request=request)
        async with request.bind(self.services):
            try:
                response = await self.endpoint(request)
                await self.announce(
                    self.events.lifecycle.on_response, response=response)
                return response
            except ClientDisconnected:
                raise
            except Exception as err:
                # While the services are still open.
                if self.find_handler(err) is None:
                    logger.critical(err, exc_info=True)
                else:
                    logger.debug(
                        repr(err), method=request.method, path=request.path)
                raise

    async def answer(self, request: Request) -> Response:
        """What `Node.__call__` does, once awaited."""
        try:
            return await self.resolve(request)
        except ClientDisconnected:
            raise
        except Exception as err:
            response = await self.handle_error(request, err)

        for name, value in request.environ.get(ERROR_HEADERS, ()):
            response.headers.setdefault(name, value)
        return response

    async def start(self, scope: Scope) -> None:
        await self.announce(self.events.lifecycle.on_init)
        await self.sinks.start(scope)

    async def stop(self) -> None:
        await self.sinks.stop()
        await self.services.aclose()

    async def __call__(
            self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await serve_lifespan(
                receive, send, lambda: self.start(scope), self.stop)

        if self.sinks and (found := self.sinks.find(scope)) is not None:
            sink, scope = found
            return await sink(scope, receive, send)

        request = self.request_cls(scope, receive)
        try:
            response = await self.answer(request)
        except ClientDisconnected:
            return
        await send_answer(response, request, receive, send)
