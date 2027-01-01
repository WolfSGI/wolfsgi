import pytest
from contextlib import contextmanager
from http import HTTPStatus
from http_session import Session
from kettu.cors import CORSPolicy
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from prejudice import (
    AllOf, AnyOf, ConstraintError, ConstraintsErrors, HTTPConstraintError,
    constrained)
from structlog.testing import capture_logs
from webtest import TestApp
from wolfsgi.wsgi.application import FAILED_REQUEST
from wolfsgi.wsgi import Application, Mapping, Request, Response
from wolfsgi.core.container import Phase, closing
from wolfsgi.core.errors import ErrorHandlers
from wolfsgi.core.parsers import BodyParser, parser
from wolfsgi.wsgi.middlewares.cors import CORS
from wolfsgi.wsgi.middlewares.session import HTTPSession
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.ui import UI
from wolfsgi.core.resolvers.routing import RouteResolver


PLAIN_500 = Response.error(500).body


class Gone(HTTPError):
    pass


class Unlisted(HTTPError):
    """Its status is not one of `HTTPStatus`."""

    def __init__(self, status):
        super().__init__(500)
        self.status = status


def failing(error, cls=Application, **options):
    """An application whose view raises an error, and those it announces."""
    app = cls(resolver=RouteResolver(), **options)
    announced = []

    @app.events.lifecycle.on_error.connect
    def on_error(sender, exc_info):
        announced.append(exc_info[1])

    app.on_error = on_error  # The signal only has a weak reference.

    @app.resolver.router.register("/")
    def fail(request):
        raise error

    return app, announced


def get(app, path="/", **options):
    return TestApp(app).get(path, expect_errors=True, **options)


def answer(status):
    def handler(request, error):
        return Response(status)
    return handler


@pytest.mark.parametrize("error, status, body", (
    (HTTPError(409, "It is taken."), 409, "It is taken."),
    (ParsingException("Malformed."), 400, "Malformed."),
    (ContentTooLarge("Too large."), 413, "Too large."),
    (HTTPConstraintError("Not yours.", status=403), 403, "Not yours."),
    (RuntimeError("secret"), 500, PLAIN_500),
    # They have no status.
    (ConstraintError("secret"), 500, PLAIN_500),
    (ConstraintsErrors(HTTPConstraintError("secret")), 500, PLAIN_500),
))
def test_default(error, status, body):
    app, _ = failing(error)
    response = get(app)
    assert (response.status_int, response.text) == (status, body)
    assert response.content_type == "text/plain"


def test_headers_of_a_constraint():
    app, _ = failing(HTTPConstraintError(
        "Who are you?", 401, {"WWW-Authenticate": "Bearer"}))
    response = get(app)
    assert (response.status_int, response.text) == (401, "Who are you?")
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("combine", (AnyOf, AllOf))
def test_error_of_a_combination(combine):
    def refuse(request):
        raise ConstraintError("secret")

    app, announced = failing(None)
    app.resolver.router.register("/refused")(constrained(combine(
        refuse, refuse, error=HTTPConstraintError("Not yours.", 403))
    )(lambda request: None))
    response = get(app, "/refused")
    assert (response.status_int, response.text) == (403, "Not yours.")
    assert announced == []


def test_handler():
    """An expected error is neither announced nor logged as critical."""
    app, announced = failing(KeyError("name"))

    def handler(request, error):
        return Response.error(404, f"{request.path} {error.args[0]}")

    assert app.errors.register(KeyError)(handler) is handler
    with capture_logs() as logs:
        response = get(app)
    assert (response.status_int, response.text) == (404, "/ name")
    assert announced == []
    assert "critical" not in {log["log_level"] for log in logs}


def test_the_request_of_the_view():
    """The same one: its body can only be read once."""
    seen = []

    class MyRequest(Request):
        pass

    app, _ = failing(HTTPError(400), request_cls=MyRequest)

    @app.resolver.router.register("/form", methods=["POST"])
    def form(request):
        seen.append((request, request.data.form))
        raise KeyError()

    @app.errors.register(KeyError)
    def handler(request, error):
        assert FAILED_REQUEST not in request.environ
        seen.append((request, request.data.form))
        return Response(400)

    TestApp(app).post("/form", {"name": "value"}, status=400)
    (first, data), (second, same) = seen
    assert first is second and isinstance(first, MyRequest)
    assert data == same == [("name", "value")]


def test_error_before_the_request():
    class Broken(Request):
        works = False

        def __init__(self, environ):
            if not self.works:
                raise KeyError()
            super().__init__(environ)

    app, announced = failing(KeyError(), request_cls=Broken)
    assert get(app).status_int == 500
    assert len(announced) == 1
    # There is no request to give to the handler.
    app.errors.register(KeyError)(answer(404))
    response = get(app)
    assert (response.status_int, response.text) == (500, PLAIN_500)


def test_the_closest_type_is_used():
    app, _ = failing(KeyError())
    app.errors.register(LookupError)(answer(410))
    assert get(app).status_int == 410
    app.errors.register(KeyError)(answer(404))
    assert get(app).status_int == 404


def test_handler_of_exception():
    """It answers to what is unexpected. The others keep their answers."""
    error = RuntimeError()
    app, announced = failing(error)
    app.errors.register(Exception)(answer(503))
    with capture_logs() as logs:
        assert get(app).status_int == 503
    assert [log["event"] for log in logs
            if log["log_level"] == "critical"] == [error, error]
    assert announced == [error]
    assert get(app, "/unknown").status_int == 404


def test_handler_of_exception_and_handle_exception():
    class Custom(Application):
        answer = Response(502)

        def handle_exception(self, exc_info, environ):
            return self.answer

    app, _ = failing(RuntimeError(), cls=Custom)
    assert get(app).status_int == 502
    app.errors.register(Exception)(answer(503))
    assert get(app).status_int == 503
    # For a debugger: the error is raised again, whatever is registered.
    app.answer = None
    with pytest.raises(RuntimeError):
        get(app)


def test_handler_of_http_error():
    app, _ = failing(HTTPError(400))
    app.errors.register(HTTPError)(answer(418))
    assert get(app).status_int == get(app, "/unknown").status_int == 418


@pytest.mark.parametrize("error, registered, expected", (
    # A status has all the errors that lead to it, and only them.
    (HTTPError(400), (400,), 400),
    (ParsingException(), (400,), 400),
    (ContentTooLarge(), (413,), 413),
    (HTTPError(413), (413,), 413),
    (HTTPError(404), (400,), None),
    (ContentTooLarge(), (400,), None),
    (KeyError(), (400, 404), None),
    # It comes before the general types, and after the precise ones.
    (HTTPError(400), (HTTPError, 400), 400),
    (HTTPError(404), (HTTPError, 400), HTTPError),
    (Gone(410), (HTTPError, 410), 410),
    (Gone(410), (HTTPError, 410, Gone), Gone),
    (ParsingException(), (ValueError, 400), 400),
    (ParsingException(), (ValueError, 400, ParsingException),
     ParsingException),
    (ContentTooLarge(), (ParsingException, 413), 413),
    (ContentTooLarge(), (ParsingException, 413, ContentTooLarge),
     ContentTooLarge),
    (HTTPConstraintError("", 401), (401,), 401),
    (HTTPConstraintError("", 401), (400, 500), None),
    (HTTPConstraintError("", 401), (HTTPConstraintError, 401), 401),
    (HTTPConstraintError("", 401), (ConstraintError, 401), 401),
    (HTTPConstraintError("", 401), (ConstraintError, HTTPError),
     ConstraintError),
    (ConstraintError(""), (HTTPConstraintError, 400), None),
    # The parents, even if wolf has an answer for the error.
    (ContentTooLarge(), (ParsingException, 400), ParsingException),
    (ParsingException(), (ValueError,), ValueError),
    # These two are for the unexpected errors.
    (HTTPError(400), (Exception, 500), None),
    (ParsingException(), (Exception, 500), None),
    (KeyError(), (Exception, 500), None),
    (HTTPError(500), (Exception, 500), 500),
    # A status that HTTP doesn't know.
    (Unlisted(520), (500, 520), 520),
))
def test_find(error, registered, expected):
    handlers = ErrorHandlers()
    for key in registered:
        handlers.register(key)(key)
    assert handlers.find(error) == expected


@pytest.mark.parametrize("status", (404, "404", HTTPStatus.NOT_FOUND))
def test_statuses_are_apart(status):
    handlers = ErrorHandlers()
    handlers.register(KeyError)("type")
    handlers.register(status)("status")
    assert handlers.types == {KeyError: "type"}
    assert handlers.statuses == {"404": "status"}
    assert handlers.for_status(404) == "status"
    assert handlers.for_status(HTTPStatus.NOT_FOUND) == "status"


def test_another_rule():
    """`for_status` is for the expected errors, and for the others."""
    class Nearest(ErrorHandlers):
        def for_status(self, status):
            return super().for_status(status // 100 * 100)

    handlers = Nearest(statuses={"400": 4, "500": 5})
    assert handlers.find(HTTPError(404)) == 4
    assert handlers.find(ContentTooLarge("")) == 4
    assert handlers.unexpected == 5


def test_contains():
    """What is registered, and not all that it answers to."""
    handlers = ErrorHandlers({LookupError: 1}, {"404": 1})
    for key in (LookupError, 404, "404", HTTPStatus.NOT_FOUND):
        assert key in handlers
    for key in (KeyError, Exception, 500):
        assert key not in handlers


def test_merge():
    common = ErrorHandlers({KeyError: 1}, {"404": 1, "500": 1})
    mine = ErrorHandlers({OSError: 2}, {"404": 2})
    merged = common | mine
    assert merged.types == {KeyError: 1, OSError: 2}
    assert merged.statuses == {"404": 2, "500": 1}
    # The merged ones are left as they were.
    assert common.types == {KeyError: 1}
    assert common.statuses == {"404": 1, "500": 1}
    same = common
    common |= mine
    assert common is same
    assert common.types == merged.types
    assert common.statuses == merged.statuses
    with pytest.raises(TypeError):
        common | {KeyError: 3}


@pytest.mark.parametrize("error, status", (
    (HTTPError(400), 422), (ParsingException(), 422), (HTTPError(404), 404),
    (HTTPConstraintError(""), 422), (HTTPConstraintError("", 404), 404)))
def test_handler_of_a_status(error, status):
    app, announced = failing(error)
    app.errors.register(400)(answer(422))
    assert get(app).status_int == status
    assert announced == []


@pytest.mark.parametrize("in_pipeline", (False, True))
def test_constrained_view(in_pipeline):
    app, announced = failing(None)

    def is_known(request, **kwargs):
        if "name" not in request.query:
            raise HTTPConstraintError("Who are you?", status=401)

    def view(request):
        return Response.html("Hello.")

    constraint = constrained(is_known)
    if in_pipeline:
        app.resolver.router.register("/hello", pipeline=(constraint,))(view)
    else:
        app.resolver.router.register("/hello")(constraint(view))

    assert get(app, "/hello?name=Ana").text == "Hello."
    response = get(app, "/hello")
    assert (response.status_int, response.text) == (401, "Who are you?")
    app.errors.register(401)(answer(418))
    assert get(app, "/hello").status_int == 418
    assert announced == []


def test_handler_of_500():
    """The same as `Exception`, and before it."""
    error = RuntimeError()
    app, announced = failing(error)
    app.errors.register(Exception)(answer(502))
    app.errors.register(500)(answer(503))
    assert get(app).status_int == 503
    assert announced == [error]
    assert get(app, "/unknown").status_int == 404


def test_merged_statuses():
    common = ErrorHandlers({KeyError: answer(404)}, {"400": answer(422)})
    mine = ErrorHandlers(statuses={"400": answer(418)})
    app, _ = failing(HTTPError(400), errors=common | mine)
    assert get(app).status_int == 418


def test_merged_handlers():
    common = ErrorHandlers({KeyError: answer(404), OSError: answer(503)})
    mine = ErrorHandlers({KeyError: answer(410)})
    app, _ = failing(KeyError(), errors=common | mine)
    assert get(app).status_int == 410
    app, _ = failing(OSError(), errors=common | mine)
    assert get(app).status_int == 503


def test_each_node_has_its_own():
    app, _ = failing(HTTPError(400))
    app.errors.register(HTTPError)(answer(418))
    app.sinks["/static"] = Mapping()
    site = Mapping({"/app": app})
    assert get(site, "/app").status_int == 418
    assert get(site, "/app/static").status_int == 404
    assert get(site, "/unknown").status_int == 404


@pytest.mark.parametrize("registered", (KeyError, Exception))
@pytest.mark.parametrize("failure", (
    RuntimeError("secret"), HTTPError(404, "secret"), KeyError("secret")))
def test_failing_handler(registered, failure):
    """The default 500 is sent: no other handler is looked for."""
    original = KeyError()
    app, announced = failing(original)
    calls = []

    def handler(request, error):
        calls.append(error)
        raise failure

    app.errors.register(HTTPError)(answer(418))
    app.errors.register(Exception)(answer(503))
    app.errors.register(registered)(handler)
    with capture_logs() as logs:
        response = get(app)
    assert (response.status_int, response.text) == (500, PLAIN_500)
    assert calls == [original]
    # An unexpected error is announced too, before its handler is called.
    assert announced == (
        [original, failure] if registered is Exception else [failure])
    assert "secret" in logs[-1]["exception"]


class ApiResponse(Response):

    @classmethod
    def error(cls, status, body=None, *, headers=None):
        if body == b"broken":
            raise RuntimeError("secret")
        return cls.json({"status": status}, status=status, headers=headers)


class ApiRequest(Request):
    response_cls = ApiResponse


@pytest.mark.parametrize("error, status", (
    (HTTPError(409), 409),
    (ParsingException("Malformed."), 400),
    (ContentTooLarge("Too large."), 413),
    (HTTPConstraintError("Not yours.", status=403), 403),
    (RuntimeError("secret"), 500),
))
def test_response_of_the_application(error, status):
    app, _ = failing(error, request_cls=ApiRequest)
    assert get(app).json == {"status": status}
    # The nodes that are not an application have the one of wolf.
    response = get(Mapping({"/app": app}), "/unknown")
    assert response.content_type == "text/plain"


def test_response_of_the_application_before_the_request():
    class Broken(ApiRequest):
        def __init__(self, environ):
            raise KeyError()

    app, _ = failing(None, request_cls=Broken)
    assert get(app).json == {"status": 500}


def test_response_of_the_application_that_fails():
    app, announced = failing(
        HTTPError(409, "broken"), request_cls=ApiRequest)
    response = get(app)
    assert (response.status_int, response.text) == (500, PLAIN_500)
    assert len(announced) == 1


@pytest.mark.parametrize("fails", ("view", "commit"))
def test_services_are_closed_first(fails):
    """The transaction is already cancelled, or its commit has failed."""
    log = []

    class Taken(Exception):
        pass

    class Database:
        pass

    @closing(Phase.COMMIT)
    @contextmanager
    def database():
        try:
            yield Database()
        except Taken:
            log.append("rollback")
            raise
        log.append("commit refused")
        raise Taken()

    app, announced = failing(None)
    app.services.register_factory(Database, database)

    @app.errors.register(Taken)
    def taken(request, error):
        log.append("handler")
        with pytest.raises(RuntimeError, match="bound"):
            request.get(Database)
        return Response(409)

    @app.resolver.router.register("/add")
    def add(request):
        request.get(Database)
        if fails == "view":
            raise Taken()
        return Response(201)

    assert get(app, "/add").status_int == 409
    assert announced == []
    assert log == [
        "rollback" if fails == "view" else "commit refused", "handler"]


def test_handler_with_services():
    """New ones, closed after it. What fails there is a 500 too."""
    opened, closed = [], []

    class Database:
        pass

    @contextmanager
    def database():
        if len(opened) == 4:
            raise OSError("The database is down.")
        opened.append(Database())
        yield opened[-1]
        closed.append(opened[-1])

    app, _ = failing(None)
    app.services.register_factory(Database, database)

    @app.resolver.router.register("/fail")
    def fail(request):
        request.get(Database)
        raise KeyError()

    @app.errors.register(KeyError)
    def handler(request, error):
        assert opened == closed
        with request.bind(app.services):
            assert request.get(Database) is opened[-1]
            return Response(404)

    assert get(app, "/fail").status_int == 404
    assert get(app, "/fail").status_int == 404
    assert len(set(opened)) == 4 and opened == closed

    @app.resolver.router.register("/down")
    def down(request):
        raise KeyError()

    response = get(app, "/down")
    assert (response.status_int, response.text) == (500, PLAIN_500)


def test_page_with_the_layout_and_the_http_session(http_session_store):
    http_session = HTTPSession(
        store=http_session_store(TTL=300),
        secret="secret", salt="salt", secure=False)
    app = Application(resolver=RouteResolver(), middlewares=(http_session,))
    ui = UI()
    app.use(ui)

    @ui.layouts.register(..., name="")
    def layout(request, view, context, name, content):
        user = request.get(Session).get("user")
        return f"<html><p>{user}</p>{content}</html>"

    @app.resolver.router.register("/login")
    def login(request):
        request.get(Session)["user"] = "Ana"
        return Response(200)

    @app.resolver.router.register("/fail")
    def fail(request):
        request.get(Session)["user"] = "Bob"
        raise HTTPError(403, "Not yours.")

    @responds(formats.HTML)
    @renderer
    def page(request, error):
        return f"<h1>{error.body.decode()}</h1>"

    @app.errors.register(HTTPError)
    def http_error(request, error):
        with request.bind(app.services):
            response = http_session(page)(request, error)
        response.status = error.status
        return response

    client = TestApp(app)
    assert "<p>None</p>" in client.get("/unknown", status=404)
    client.get("/login")
    # What the view changed in the HTTP session was not saved.
    for _ in range(2):
        response = client.get("/fail", status=403)
        assert response.text == (
            "<html><p>Ana</p><h1>Not yours.</h1></html>")
        assert response.content_type == "text/html"


def test_cors():
    app, _ = failing(KeyError(), middlewares=(
        CORS(policy=CORSPolicy(origin="https://app.test")),))
    app.errors.register(KeyError)(answer(404))
    assert get(app).headers[
        "Access-Control-Allow-Origin"] == "https://app.test"


MULTIPART = "multipart/form-data; boundary=frontier"


@pytest.mark.parametrize("content_type, body, error, status", (
    ("application/json", b"{", ParsingException, 400),
    ("application/json", b'"' + b"x" * 100 + b'"', ContentTooLarge, 413),
    (MULTIPART, b"no frontier", ParsingException, 400),
    (MULTIPART, b"x" * 100, ContentTooLarge, 413),
    ("text/plain", b"x", ParsingException, 400),
))
def test_refused_body(content_type, body, error, status):
    """The handlers are found by type, as with a ASGI server."""
    class SmallRequest(Request):
        body_parser = BodyParser(parser, max_size=50)

    @SmallRequest.body_parser.register("text/plain")
    def refuse(body, bodies, /, **options):
        raise ValueError("Refused.")

    def send(**options):
        app = Application(request_cls=SmallRequest, **options)

        @app.resolver.router.register("/", methods=["POST"])
        def view(request):
            return Response.json(request.data.json)

        return TestApp(app, lint=False).post(
            "/", body, headers={"Content-Type": content_type},
            expect_errors=True).status_int

    assert send() == status
    assert send(errors=ErrorHandlers({error: answer(418)})) == 418
    assert send(errors=ErrorHandlers({}, {str(status): answer(418)})) == 418
