import sys
from dataclasses import dataclass, field
from traceback import format_exception

import structlog
from wolfsgi.core.application import BaseApplication
from wolfsgi.core.pipeline import Wrapper, chain_wrap
from wolfsgi.core.request import register_request_services
from wolfsgi.core.resolvers import URIResolver
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.core.utils import immutable_cached_property
from wolfsgi.wsgi.nodes import Mapping, Node
from wolfsgi.wsgi.request import Request
from wolfsgi.wsgi.response import Response
from wolfsgi.wsgi.types import WSGIEnviron, WSGICallable, ExceptionInfo


logger = structlog.get_logger("wolfsgi.wsgi.application")

# In the environ, the request that failed, if it was already created: a new one
# could not read the body again. `Node` only knows the environ, as an error can
# also come before the request.
FAILED_REQUEST = "wolfsgi.failed_request"


# An application is only equal to itself, and can be the key of a dict.
@dataclass(kw_only=True, repr=False, eq=False)
class Application(BaseApplication, Node):
    resolver: URIResolver = field(default_factory=RouteResolver)
    request_cls: type[Request] = Request
    sinks: Mapping = field(default_factory=Mapping)
    # Those of the components: see `wrap_resolver`.
    last_middlewares: tuple[Wrapper, ...] = field(default=(), init=False)

    def __post_init__(self):
        super().__post_init__()
        self.services.register_value(Application, self)
        register_request_services(self.services, Request)

    def wrap_resolver(self, middleware: Wrapper) -> None:
        """Add a middleware after all the others, for a component.

        It remains the last one if `middlewares` changes. It is only added once.
        """
        if middleware not in self.last_middlewares:
            self.last_middlewares = (*self.last_middlewares, middleware)
            # Made again, if a request has already been answered.
            self.__dict__.pop("endpoint", None)

    @immutable_cached_property
    def endpoint(self):
        return chain_wrap(
            (*self.middlewares, *self.last_middlewares),
            self.resolver.resolve)

    def handle_exception(self, exc_info: ExceptionInfo, environ: WSGIEnviron):
        """Override from the Node class to handle errors as 500 responses.

        The client is not told about the error: its message could contain a
        path, a query or some personal data.

        A handler of `Exception`, or of 500, replaces this response, but not a
        None.
        """
        # No traceback here. Showing it may read the local variables, and the
        # services they depend on are closed: see `respond`.
        logger.critical(exc_info[1], exc_info=False)
        self.events.lifecycle.on_error.send(self, exc_info=exc_info)
        return self.request_cls.response_cls.error(500)

    def handle_error(
            self,
            error: Exception,
            environ: WSGIEnviron
    ) -> WSGICallable | None:
        """Override from the Node class to use the handlers in `errors`.

        If a handler fails, no other one is tried: the answer is a 500 that
        depends on nothing.
        """
        request = environ.pop(FAILED_REQUEST, None)
        handler = self.find_handler(error)
        if handler is None:
            answer = self.handle_exception(sys.exc_info(), environ)
            handler = self.errors.unexpected
            if answer is None or handler is None:
                return answer
        try:
            # Without a request, the error comes from what precedes it.
            return handler(request or self.request_cls(environ), error)
        except Exception as err:
            # As a text: the services that the handler had are closed.
            logger.critical(
                "An error handler failed.",
                exception="".join(format_exception(err)).rstrip())
            self.events.lifecycle.on_error.send(self, exc_info=sys.exc_info())
            # That of wolf: the one of the application may be what fails.
            return Response.error(500)

    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        if self.sinks:
            sink = self.sinks.find(environ)
            if sink is not None:
                return sink

        request = self.request_cls(environ)
        try:
            self.events.lifecycle.on_request.send(self, request=request)
            with request.bind(self.services):
                return self.respond(request)
        except Exception:
            environ[FAILED_REQUEST] = request
            raise

    def respond(self, request: Request) -> WSGICallable:
        """Call the view and the middlewares, while the services are open."""
        try:
            response = self.endpoint(request)
            self.events.lifecycle.on_response.send(self, response=response)
            return response
        except Exception as err:
            if self.find_handler(err) is None:
                # While the services are still open.
                logger.critical(err, exc_info=True)
            else:
                # An expected answer: a traceback would take much longer than
                # the request itself.
                logger.debug(
                    repr(err),
                    method=request.environ.get("REQUEST_METHOD"),
                    path=request.environ.get("PATH_INFO"))
            raise
