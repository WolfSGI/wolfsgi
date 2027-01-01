"""What an application answers after an error.

By default, the errors are described by the `error` method of the response, in
plain text. An application has its own answers, by type of error or by status::

    @app.errors.register(IntegrityError)
    def conflict(request, error):
        return Response.error(409, "It already exists.")

    @app.errors.register(404)
    def not_found(request, error):
        return Response.html(NOT_FOUND, status=404)

    @app.errors.register("4**")
    def refused(request, error):
        return Response.html(REFUSED, status=getattr(error, "status", 400))

They are called once the services of the request are closed: the SQL session
is already rolled back. This is why they are also given the errors of the
services that fail while closing, such as a refused SQL commit.
"""
from collections.abc import Callable, Mapping
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from kettu.types import HTTPCode
from prejudice.errors import HTTPConstraintError
from signature_registries import TypedValue
from wolfsgi.core.abc.request import RequestProtocol
from wolfsgi.core.abc.response import ResponseProtocol


Handler = Callable[[RequestProtocol, Exception], ResponseProtocol]


# In the environ or the scope, the headers to add to an error that becomes a
# response. A middleware can't do it: a service can fail after it, while it is
# closed.
ERROR_HEADERS = "wolfsgi.error_headers"

# The status of the expected errors that don't have their own.
STATUSES = {ParsingException: 400, ContentTooLarge: 413}

# Those that have one, in `status`.
WITH_STATUS = (HTTPError, HTTPConstraintError)


class ErrorHandlers:
    """Some handlers, by type of error in `types`, by status in `statuses`.

    The keys of `statuses` are texts: "404", or a family as below.
    A status is for all the errors that lead to it: 400 has the `HTTPError` and
    the `HTTPConstraintError` of this status, and the `ParsingException`.
    A family of statuses is a text, where a star is a digit: "41*" or "4**".

    `common | mine` has the handlers of both: `mine` comes first.
    """
    types: TypedValue[Exception, Handler]
    statuses: dict[str, Handler]

    def __init__(
            self,
            types: Mapping[type[Exception], Handler] | None = None,
            statuses: Mapping[str, Handler] | None = None
    ):
        self.types = TypedValue(types or {})
        self.statuses = dict(statuses or {})

    def __contains__(self, error: type[Exception] | HTTPCode | str) -> bool:
        """If this very type, status or family is registered.

        `find` also follows the inheritance and the families.
        """
        if isinstance(error, type):
            return error in self.types
        return str(error) in self.statuses

    def __or__(self, other: "ErrorHandlers") -> "ErrorHandlers":
        if not isinstance(other, ErrorHandlers):
            return NotImplemented
        return self.__class__(
            self.types | other.types, self.statuses | other.statuses)

    def __ior__(self, other: "ErrorHandlers") -> "ErrorHandlers":
        if not isinstance(other, ErrorHandlers):
            return NotImplemented
        self.types |= other.types
        self.statuses |= other.statuses
        return self

    def register(self, error: type[Exception] | HTTPCode | str | int):
        """For a type of error, a status or a family of statuses."""
        def add(handler: Handler) -> Handler:
            if isinstance(error, type):
                self.types[error] = handler
            else:
                self.statuses[str(error)] = handler
            return handler
        return add

    def for_status(self, status: HTTPCode) -> Handler | None:
        """The handler of a status, or of its closest family.

        For a 418: 418, then "41*", then "4**".
        """
        code = str(status)
        return (
            self.statuses.get(code)
            or self.statuses.get(f"{code[:2]}*")
            or self.statuses.get(f"{code[0]}**")
        )

    def find(self, error: Exception) -> Handler | None:
        """The handler of the closest type, from the error to its parents.

        The status comes just before `HTTPError` and `HTTPConstraintError`,
        which have them all, and just after the other types that lead to it.
        An error that only `Exception` has is not found: see `unexpected`.
        """
        status = None
        for error_type in type(error).__mro__:
            if error_type is Exception:
                break
            if error_type in WITH_STATUS and (
                    handler := self.for_status(error.status)):
                return handler
            if error_type in self.types:
                return self.types[error_type]
            if status is None and error_type in STATUSES:
                # Only the closest one: a 413 is not a 400.
                status = STATUSES[error_type]
                if handler := self.for_status(status):
                    return handler
        return None

    @property
    def unexpected(self) -> Handler | None:
        """What answers to the errors that nobody expected."""
        return self.for_status(500) or self.types.get(Exception)


# The expected errors of any node. The handlers of an application prevail.
DEFAULTS = ErrorHandlers()


@DEFAULTS.register(HTTPError)
def http_error(
        request: RequestProtocol, error: HTTPError) -> ResponseProtocol:
    return request.response_cls.from_httperror(error)


@DEFAULTS.register(HTTPConstraintError)
def refused(
        request: RequestProtocol,
        error: HTTPConstraintError
) -> ResponseProtocol:
    # A `ConstraintError` without a status is not about HTTP: it has no answer.
    return request.response_cls.error(
        error.status, error.message, headers=error.headers)


@DEFAULTS.register(ParsingException)
def malformed(
        request: RequestProtocol, error: ParsingException) -> ResponseProtocol:
    # The request is malformed: this is not an error of the server.
    return request.response_cls.error(400, str(error))


@DEFAULTS.register(ContentTooLarge)
def too_large(
        request: RequestProtocol, error: ContentTooLarge) -> ResponseProtocol:
    return request.response_cls.error(413, str(error))
