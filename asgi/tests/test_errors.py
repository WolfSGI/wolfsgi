import asyncio
import httpx
import pytest
import threading
from contextlib import asynccontextmanager
from kettu.cors import CORSPolicy
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from prejudice import ConstraintError, HTTPConstraintError, constrained
from wolfsgi.core.container import Phase, closing
from wolfsgi.core import response as wolf_response
from wolfsgi.core.errors import ErrorHandlers
from wolfsgi.core.parsers import BodyParser, parser
from wolfsgi.asgi import Application, Request, Response
from wolfsgi.asgi.middlewares import CORS


PROBLEM = "application/problem+json"


def get(app, path="/"):
    async def main():
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test") as client:
            return await client.get(path)
    return asyncio.run(main())


def failing(error, **options):
    """An application whose view raises an error, and those it announces."""
    app = Application(**options)
    announced = []

    @app.events.lifecycle.on_error.connect
    def on_error(sender, exc_info):
        announced.append(exc_info[1])

    app.on_error = on_error  # The signal only has a weak reference.

    @app.resolver.router.register("/")
    async def fail(request):
        raise error

    return app, announced


@pytest.mark.parametrize("error, expected", (
    (HTTPError(409, "It is taken."),
     {"status": 409, "title": "Conflict", "detail": "It is taken."}),
    (HTTPError(404), {"status": 404, "title": "Not Found",
                      "detail": "Nothing matches the given URI"}),
    (HTTPError(400, b"\xff"),
     {"status": 400, "title": "Bad Request", "detail": "\ufffd"}),
    (ParsingException("Malformed."),
     {"status": 400, "title": "Bad Request", "detail": "Malformed."}),
    (HTTPConstraintError("Not yours.", status=403),
     {"status": 403, "title": "Forbidden", "detail": "Not yours."}),
))
def test_default(error, expected):
    app, announced = failing(error)
    response = get(app)
    assert response.headers["content-type"] == PROBLEM
    assert response.json() == expected
    assert response.status_code == expected["status"]
    assert announced == []


@pytest.mark.parametrize("error", (
    RuntimeError("secret"), ConstraintError("secret")))
def test_unexpected(error):
    app, announced = failing(error)
    response = get(app)
    assert response.status_code == 500 and "secret" not in response.text
    assert response.headers["content-type"] == PROBLEM
    assert announced == [error]


def test_http_error_with_its_own_type():
    app, _ = failing(HTTPError(
        400, "<p>No</p>", headers={"Content-Type": "text/html"}))
    response = get(app)
    assert response.text == "<p>No</p>"
    assert response.headers["content-type"] == "text/html"


def test_http_error_headers():
    app, _ = failing(HTTPError(401, headers={"WWW-Authenticate": "Bearer"}))
    assert get(app).headers["www-authenticate"] == "Bearer"
    app, _ = failing(HTTPError(304, headers={"ETag": '"1"'}))
    response = get(app)
    assert response.content == b"" and response.headers["etag"] == '"1"'
    assert "content-type" not in response.headers


def test_constraint_headers():
    app, _ = failing(HTTPConstraintError(
        "Who are you?", 401, {"WWW-Authenticate": "Bearer"}))
    response = get(app)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"] == "Who are you?"


def test_error_response():
    response = Response.error(422, "Not valid.", fields=["name"])
    assert response.status == 422
    assert response.body == (
        b'{"status":422,"title":"%s","detail":"Not valid.",'
        b'"fields":["name"]}' % response.status.phrase.encode())


@pytest.mark.parametrize("is_async", (False, True))
def test_handler(is_async):
    app, announced = failing(KeyError("name"))
    loop_thread = threading.get_ident()

    def handle(request, error):
        assert (threading.get_ident() == loop_thread) is is_async
        return Response.error(404, f"{request.path} {error.args[0]}")

    async def async_handle(request, error):
        return handle(request, error)

    handler = async_handle if is_async else handle
    assert app.errors.register(KeyError)(handler) is handler
    response = get(app)
    assert response.status_code == 404
    assert response.json()["detail"] == "/ name"
    assert announced == []  # It was expected.


def answer(status):
    async def handler(request, error):
        return Response(status)
    return handler


def test_the_closest_type_is_used():
    app, _ = failing(KeyError())
    app.errors.register(LookupError)(answer(410))
    assert get(app).status_code == 410
    app.errors.register(KeyError)(answer(404))
    assert get(app).status_code == 404


def test_handler_of_exception():
    """It answers to what is unexpected. The others keep their answers."""
    error = RuntimeError()
    app, announced = failing(error)
    app.errors.register(Exception)(answer(503))
    assert get(app).status_code == 503
    assert announced == [error]
    assert get(app, "/unknown").status_code == 404


def test_handler_of_a_status():
    app, announced = failing(ParsingException("Malformed."))
    app.errors.register(400)(answer(418))
    app.errors.register(404)(answer(410))
    assert get(app).status_code == 418
    assert get(app, "/unknown").status_code == 410
    assert announced == []


@pytest.mark.parametrize("in_pipeline", (False, True))
@pytest.mark.parametrize("is_async", (False, True))
def test_constrained_view(is_async, in_pipeline):
    app, announced = failing(None)

    def is_known(request, **kwargs):
        if "name" not in request.query:
            raise HTTPConstraintError("Who are you?", status=401)

    def view(request):
        return Response(200, "Hello.")

    async def async_view(request):
        return view(request)

    chosen = async_view if is_async else view
    constraint = constrained(is_known)
    if in_pipeline:
        app.resolver.router.register("/hello", pipeline=(constraint,))(chosen)
    else:
        app.resolver.router.register("/hello")(constraint(chosen))
    assert get(app, "/hello?name=Ana").text == "Hello."
    response = get(app, "/hello")
    assert response.status_code == 401
    assert response.json()["detail"] == "Who are you?"
    app.errors.register(401)(answer(418))
    assert get(app, "/hello").status_code == 418
    assert announced == []


def test_handler_of_500():
    error = RuntimeError()
    app, announced = failing(error)
    app.errors.register(500)(answer(503))
    assert get(app).status_code == 503 and announced == [error]


def test_default_answers_stay_in_the_loop():
    """A 404 doesn't need a thread, and doesn't wait for a free one."""
    threads = []

    class OwnResponse(Response):
        @classmethod
        def error(cls, *args, **kwargs):
            threads.append(threading.get_ident())
            return super().error(*args, **kwargs)

    class OwnRequest(Request):
        response_cls = OwnResponse

    app, _ = failing(RuntimeError(), request_cls=OwnRequest)
    assert get(app).status_code == 500
    assert get(app, "/unknown").status_code == 404
    assert threads == [threading.get_ident()] * 2


def test_response_cls():
    """The one of wolf gives its own format: a plain text."""
    class TextRequest(Request):
        response_cls = wolf_response.BaseResponse

    app, _ = failing(HTTPError(400, "No."), request_cls=TextRequest)
    assert get(app).text == "No."


def test_handler_of_http_error():
    app, _ = failing(HTTPError(400))
    app.errors.register(HTTPError)(answer(418))
    assert get(app).status_code == get(app, "/unknown").status_code == 418


def test_merged_handlers():
    common = ErrorHandlers({KeyError: answer(404), OSError: answer(503)})
    mine = ErrorHandlers({KeyError: answer(410)})
    app, _ = failing(KeyError(), errors=common | mine)
    assert get(app).status_code == 410
    app, _ = failing(OSError(), errors=common | mine)
    assert get(app).status_code == 503


@pytest.mark.parametrize("registered", (KeyError, Exception))
@pytest.mark.parametrize("is_async", (False, True))
@pytest.mark.parametrize("failure", (
    RuntimeError("secret"), HTTPError(404, "secret"), KeyError("secret")))
def test_failing_handler(registered, is_async, failure):
    """The default 500 is sent: no other handler is looked for."""
    original = KeyError()
    app, announced = failing(original)
    calls = []

    def handler(request, error):
        calls.append(error)
        raise failure

    async def async_handler(request, error):
        handler(request, error)

    app.errors.register(HTTPError)(answer(418))
    app.errors.register(Exception)(answer(503))
    app.errors.register(registered)(async_handler if is_async else handler)
    response = get(app)
    assert response.status_code == 500 and "secret" not in response.text
    assert response.headers["content-type"] == PROBLEM
    assert calls == [original]
    # An unexpected error is announced too, before its handler is called.
    assert announced == (
        [original, failure] if registered is Exception else [failure])


def test_handler_with_services():
    """It can bind the request again. What fails there is a 500 too."""
    app, _ = failing(KeyError())
    works = [True, False]

    async def number():
        if not works.pop(0):
            raise OSError("The database is down.")
        return 12

    app.services.register_factory(int, number)

    @app.errors.register(KeyError)
    async def handler(request, error):
        async with request.bind(app.services):
            return Response.error(404, str(await request.aget(int)))

    assert get(app).json()["detail"] == "12"
    response = get(app)
    assert response.status_code == 500 and "down" not in response.text


@pytest.mark.parametrize("fails", ("view", "commit"))
def test_services_are_closed_first(fails):
    """The transaction is already cancelled, or its commit has failed."""
    log = []

    class Taken(Exception):
        pass

    class Database:
        pass

    @closing(Phase.COMMIT)
    @asynccontextmanager
    async def database():
        try:
            yield Database()
        except Taken:
            log.append("rollback")
            raise
        log.append("commit refused")
        raise Taken()

    app = Application()
    app.services.register_factory(Database, database)

    @app.errors.register(Taken)
    async def taken(request, error):
        log.append("handler")
        with pytest.raises(RuntimeError, match="bound"):
            request.get(Database)
        return Response.error(409)

    @app.resolver.router.register("/")
    async def view(request):
        await request.aget(Database)
        if fails == "view":
            raise Taken()
        return Response(201)

    assert get(app).status_code == 409
    assert log == [
        "rollback" if fails == "view" else "commit refused", "handler"]


def test_cors():
    app, _ = failing(KeyError(), middlewares=(
        CORS(policy=CORSPolicy(origin="https://app.test")),))
    app.errors.register(KeyError)(answer(404))
    assert get(app).headers[
        "access-control-allow-origin"] == "https://app.test"


MULTIPART = "multipart/form-data; boundary=frontier"


@pytest.mark.parametrize("content_type, body, error, status", (
    ("application/json", b"{", ParsingException, 400),
    ("application/json", b'"' + b"x" * 100 + b'"', ContentTooLarge, 413),
    (MULTIPART, b"no frontier", ParsingException, 400),
    (MULTIPART, b"x" * 100, ContentTooLarge, 413),
    ("text/plain", b"x", ParsingException, 400),
))
def test_refused_body(content_type, body, error, status):
    """The handlers are found by type, as with a WSGI server."""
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

        async def main():
            async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://test") as client:
                return await client.post(
                    "/", content=body, headers={"Content-Type": content_type})

        return asyncio.run(main()).status_code

    assert send() == status
    assert send(errors=ErrorHandlers({error: answer(418)})) == 418
    assert send(errors=ErrorHandlers({}, {str(status): answer(418)})) == 418
