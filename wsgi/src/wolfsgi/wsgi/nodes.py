import sys
import structlog
from abc import ABC, abstractmethod
from kettu.exceptions import HTTPError
from kettu.headers import parse_wsgi_path
from wolfsgi.core.errors import DEFAULTS, ERROR_HEADERS
from wolfsgi.core.mounts import BaseMapping
from wolfsgi.wsgi.request import Request
from wolfsgi.wsgi.response import Response
from wolfsgi.wsgi.types import (
    WSGICallable, WSGIEnviron, StartResponse, ExceptionInfo)


logger = structlog.get_logger("wolfsgi.wsgi.nodes")


class Node(ABC, WSGICallable):

    @abstractmethod
    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        pass

    def handle_exception(
            self,
            exc_info: ExceptionInfo,
            environ: WSGIEnviron
    ) -> WSGICallable | None:
        """Log an unexpected error, and answer with a 500.

        The client is not told about the error. Override it to answer
        something else, or to return None: the error is then raised again, for
        the node or the server that called this one.
        """
        logger.critical(exc_info[1], exc_info=exc_info)
        return Response.error(500)

    def handle_error(
            self,
            error: Exception,
            environ: WSGIEnviron
    ) -> WSGICallable | None:
        """What to answer to an error, or None to raise it again."""
        handler = DEFAULTS.find(error)
        if handler is None:
            return self.handle_exception(sys.exc_info(), environ)
        return handler(Request(environ), error)

    def __call__(self, environ: WSGIEnviron, start_response: StartResponse):
        try:
            wsgicallable = self.resolve(environ)
        except Exception as err:
            wsgicallable = self.handle_error(err, environ)
            if wsgicallable is None:
                raise
        else:
            return wsgicallable(environ, start_response)

        headers = getattr(wsgicallable, "headers", None)
        if headers is not None:
            for name, value in environ.get(ERROR_HEADERS, ()):
                headers.setdefault(name, value)
        return wsgicallable(environ, start_response)


class Mapping(Node, BaseMapping[WSGICallable]):
    """Some scripts by path. "admin", "/admin" and "/admin/" are the same."""

    def find(self, environ: WSGIEnviron) -> WSGICallable | None:
        """The script of a path, if any. The environ is adapted to it."""
        # The server can omit the empty variables: see the PEP 3333.
        # Normalized as `request.path`: the application under "/" would see
        # "/admin" in "//admin", if it was not found here.
        path = parse_wsgi_path(environ.get("PATH_INFO") or "/")
        path = path.encode("utf-8").decode("latin-1")
        current = path
        while (script := self.data.get(current)) is None:
            if current == "/":
                return None
            current = current.rpartition("/")[0] or "/"
        if current != "/":
            environ["SCRIPT_NAME"] = environ.get("SCRIPT_NAME", "") + current
            path = path.removeprefix(current) or "/"
        environ["PATH_INFO"] = path
        return script

    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        script = self.find(environ)
        if script is None:
            raise HTTPError(404)
        return script
