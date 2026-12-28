import asyncio
import threading
import fakeredis
import httpx
import pytest
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from authsources.identity import User
from authsources.protocols import Challenge, Getter, Preflight
from authsources.source import Source, SourceAction
from authsources.sources.mapping import DictSource, Login
from http_session import Session as BrowserSession, Store
from http_session_redis import AsyncRedisStore
from kettu.cors import CORSPolicy
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from kettu.headers import BasicAuthParams
from wolfsgi.core.container import Phase, closing
from wolfsgi.core.parsers import BodyParser, parser
from wolfsgi.asgi import (
    FileWrapperResponse, Response, Application, Request, WebSocketResponse,
    as_async)
from wolfsgi.asgi.auth import BaseAuthenticator, SessionAuthenticator
from wolfsgi.asgi.decorators import ondemand, responds
from wolfsgi.core import formats
from wolfsgi.asgi.middlewares import CORS, HTTPSession, NoAnonymous, Protected
from wolfsgi.asgi.threads import in_thread


pytestmark = pytest.mark.anyio


def call(app, method="GET", path="/", root_path="", **options):
    async def main():
        transport = httpx.ASGITransport(app=app, root_path=root_path)
        async with httpx.AsyncClient(
                transport=transport, base_url="http://test") as client:
            return await client.request(method, path, **options)
    return asyncio.run(main())


@pytest.fixture
def app():
    return Application()


@pytest.fixture
def view(app):
    """Register the view of "/", for GET and POST."""
    return app.resolver.router.register("/", methods=["GET", "POST"])


class Work:
    pass


def log_service(app, log, phase=Phase.COMMIT, sync=False):

    @closing(phase)
    @contextmanager
    def work():
        try:
            yield Work()
        except BaseException as err:
            log.append(type(err).__name__)
            raise
        else:
            log.append("saved")

    @closing(phase)
    @asynccontextmanager
    async def async_work():
        with work() as service:
            await asyncio.sleep(0)
            yield service
            await asyncio.sleep(0)

    app.services.register_factory(Work, work if sync else async_work)


def test_views(app):
    loop_thread = []

    @app.resolver.router.register("/async/{name}")
    async def in_loop(request):
        loop_thread.append(threading.get_ident())
        return Response(200, request.route.params["name"])

    @app.resolver.router.register("/sync")
    def in_a_thread(request):
        assert threading.get_ident() != loop_thread[0]
        return Response(200, "sync")

    response = call(app, path="/async/caf%C3%A9")
    assert (response.status_code, response.text) == (200, "café")
    assert response.headers["content-length"] == "5"
    assert call(app, path="/sync").text == "sync"
    assert call(app, path="/unknown").status_code == 404
    assert call(app, "DELETE", "/sync").status_code == 405
    head = call(app, "HEAD", "/sync")
    assert head.headers["content-length"] == "4" and head.content == b""


def test_pipeline_of_a_sync_view(app):
    def middleware(handler):
        async def wrapped(request):
            response = await handler(request)
            response.headers["X-Seen"] = "yes"
            return response
        return wrapped

    @app.resolver.router.register("/", pipeline=[middleware])
    def view(request):
        return Response(200)

    assert call(app).headers["x-seen"] == "yes"


def test_root_path(app):
    @app.resolver.router.register("/page")
    async def page(request):
        return Response(200, request.uri())

    assert call(
        app, path="/site/page", root_path="/site"
    ).text == "http://test/site/page"


def test_error(app, view):
    errors = []
    app.events.lifecycle.on_error.connect(
        lambda sender, exc_info: errors.append(exc_info[0]), weak=False)

    @view
    async def fail(request):
        raise RuntimeError("secret")

    response = call(app)
    assert response.status_code == 500 and "secret" not in response.text
    assert errors == [RuntimeError]


@pytest.mark.parametrize("sync", (True, False))
def test_services(app, sync):
    log = []
    log_service(app, log, sync=sync)

    @app.resolver.router.register("/ok")
    @ondemand
    async def ok(work: Work):
        return Response(200)

    @app.resolver.router.register("/refused")
    @ondemand
    async def refused(work: Work):
        raise HTTPError(400)

    assert call(app, path="/ok").status_code == 200
    assert call(app, path="/refused").status_code == 400
    assert log == ["saved", "HTTPError"]


def test_failing_service_is_a_500(app, view):
    log = []
    log_service(app, log, Phase.AFTER_COMMIT)

    class Database:
        pass

    @closing(Phase.COMMIT)
    @asynccontextmanager
    async def database():
        yield Database()
        raise OSError("no space left")

    app.services.register_factory(Database, database)

    @view
    @ondemand
    async def save(work: Work, database: Database):
        return Response(200)

    assert call(app).status_code == 500
    assert log == ["OSError"]


@pytest.mark.parametrize("sync", (True, False))
def test_data(app, view, sync):
    if sync:
        @view
        def post(request):
            data = request.data
            assert request.get(Data) is data
            return Response.json([data.json, repr(data.form)])
    else:
        @view
        @ondemand
        async def post(data: Data):
            return Response.json([data.json, repr(data.form)])

    assert call(app, "POST", json={"a": 1}).json()[0] == {"a": 1}
    assert call(app, "POST", data={"a": "é"}).json()[1] == "[('a', 'é')]"
    files = {"file": ("a.txt", b"x" * 200_000)}
    assert "'file'" in call(app, "POST", files=files).json()[1]
    assert call(app, "POST", content=b"{", headers={
        "Content-Type": "application/json"}).status_code == 400
    assert call(app, "POST", content=b"{", headers={
        "Content-Type": "multipart/form-data"}).status_code == 400


def test_max_size():
    class SmallRequest(Request):
        body_parser = BodyParser(parser, max_size=1000)

    app = Application(request_cls=SmallRequest)

    @app.resolver.router.register("/", methods=["POST"])
    async def post(request):
        await request.aget(Data)
        return Response(200)

    async def chunks():
        for _ in range(20):
            yield b"x" * 100

    json = {"Content-Type": "application/json"}
    assert call(app, "POST", content=b"[]", headers=json).status_code == 200
    assert call(
        app, "POST", content=b"x" * 2000, headers=json).status_code == 413
    assert call(
        app, "POST", content=chunks(), headers=json).status_code == 413


def test_data_in_the_loop(app, view):
    @view
    async def post(request):
        with pytest.raises(RuntimeError, match="aget"):
            request.data
        return Response(204)

    assert call(app, "POST", json={}).status_code == 204


class MemoryStore(Store):

    def __init__(self):
        self.content = {}

    def get(self, sid):
        return self.content.get(sid)

    def set(self, sid, session):
        self.content[sid] = dict(session)

    def delete(self, sid):
        del self.content[sid]

    clear = delete


async def test_http_session():
    app = Application(middlewares=(HTTPSession(
        store=MemoryStore(), secret="s", salt="s", secure=False),))

    @app.resolver.router.register("/")
    async def count(request):
        session = request.get(BrowserSession)
        session["n"] = session.get("n", 0) + 1
        return Response(200, str(session["n"]))

    @app.resolver.router.register("/unused")
    async def unused(request):
        return Response(200)

    async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test") as client:
        assert "set-cookie" not in (await client.get("/unused")).headers
        found = [(await client.get("/")).text for _ in range(3)]
        assert found == ["1", "2", "3"]


def redis_store(TTL=3600):
    return AsyncRedisStore(
        fakeredis.FakeAsyncRedis(server=fakeredis.FakeServer()), TTL)


@pytest.mark.parametrize("make_store", [MemoryStore, redis_store])
async def test_awaited_http_session(make_store):
    """It is read without blocking the loop, whatever the store."""
    app = Application(middlewares=(HTTPSession(
        store=make_store(), secret="s", salt="s", secure=False),))
    register = app.resolver.router.register

    def add_one(session):
        session["n"] = session.get("n", 0) + 1
        return Response(200, str(session["n"]))

    @register("/async")
    @ondemand
    async def in_loop(session: BrowserSession):
        return add_one(session)

    @register("/sync")
    @ondemand
    def in_a_thread(session: BrowserSession):
        return add_one(session)

    @register("/renew")
    @ondemand
    async def renew(session: BrowserSession):
        session.renew()
        return Response(204)

    @register("/read")
    @ondemand
    async def read(session: BrowserSession):
        return Response(200, str(session.get("n")))

    async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test") as client:
        found = [(await client.get(path)).text for path in (
            "/async", "/async", "/sync", "/read")]
        assert found == ["1", "2", "3", "3"]

        previous = client.cookies["sid"]
        await client.get("/renew")
        assert client.cookies["sid"].split(".")[0] != previous.split(".")[0]
        assert (await client.get("/read")).text == "3"

        # The previous one is deleted.
        client.cookies.clear()
        response = await client.get(
            "/read", headers={"Cookie": f"sid={previous}"})
        assert response.text == "None"


async def test_logout_cancelled_while_saving():
    """The client leaves: the HTTP session it had is deleted anyway."""
    saving = asyncio.Event()

    class SlowStore(AsyncRedisStore):

        async def set(self, sid, session):
            await super().set(sid, session)
            saving.set()
            await asyncio.sleep(0.05)

    middleware = HTTPSession(
        store=SlowStore(redis_store().redis, 60), secret="s", salt="s")
    app = Application(middlewares=(middleware,))

    @app.resolver.router.register("/")
    @ondemand
    async def logout(session: BrowserSession):
        session.clear()
        session.renew()
        return Response(204)

    store = middleware.store
    await AsyncRedisStore.set(store, "known", {"user": "bob"})
    cookie = f"sid={middleware.manager.sign_id('known')}"
    async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test") as client:
        leaving = asyncio.create_task(
            client.get("/", headers={"Cookie": cookie}))
        await saving.wait()
        leaving.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leaving
    assert await store.get("known") == {}


def test_http_session_in_a_thread():
    """A store that blocks never runs in the loop, with `aget`."""
    threads = []

    class Watched(MemoryStore):
        def get(self, sid):
            threads.append(threading.get_ident())
            return super().get(sid)

        def set(self, sid, session):
            threads.append(threading.get_ident())
            super().set(sid, session)

    middleware = HTTPSession(
        store=Watched(), secret="s", salt="s", secure=False)
    app = Application(middlewares=(middleware,))

    @app.resolver.router.register("/")
    async def view(request):
        (await request.aget(BrowserSession))["n"] = 1
        return Response(204)

    cookie = f"sid={middleware.manager.sign_id('known')}"
    assert call(app, headers={"Cookie": cookie}).status_code == 204
    assert len(threads) == 2 and threading.get_ident() not in threads


def test_async_store_without_aget():
    middleware = HTTPSession(
        store=redis_store(), secret="s", salt="s", secure=False)
    app = Application(middlewares=(middleware,))

    @app.resolver.router.register("/")
    async def view(request):
        with pytest.raises(RuntimeError, match="aget"):
            request.get(BrowserSession).get("n")
        return Response(204)

    cookie = f"sid={middleware.manager.sign_id('known')}"
    assert call(app, headers={"Cookie": cookie}).status_code == 204


def test_bodies(app, tmp_path):
    register = app.resolver.router.register
    file = tmp_path / "file"
    file.write_bytes(b"f" * 200_000)
    finished = []

    async def async_blocks():
        yield b"a"
        yield b"b"

    @register("/async")
    async def async_stream(request):
        response = Response(200, async_blocks())
        response.add_finisher(finished.append)
        return response

    @register("/sync")
    async def sync_stream(request):
        return Response(200, iter([b"a", b"b"]))

    @register("/file")
    async def send_file(request):
        return FileWrapperResponse(file)

    assert call(app, path="/async").text == "ab" and len(finished) == 1
    assert call(app, path="/sync").text == "ab"
    response = call(app, path="/file")
    assert response.content == file.read_bytes()
    assert response.headers["content-length"] == "200000"


def test_finishers(app, view):
    """They run in their order, once everything is sent."""
    log = []

    def in_a_thread(response):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        log.append("sync")

    async def in_the_loop(response):
        await asyncio.sleep(0)
        log.append("async")

    @view
    async def with_finishers(request):
        response = Response(200, "text")
        for finisher in (in_the_loop, in_a_thread, in_the_loop):
            response.add_finisher(finisher)
        return response

    @app.resolver.router.register("/chat")
    async def chat(request):
        async def talk(socket):
            log.append("talk")
        response = WebSocketResponse(talk)
        response.add_finisher(in_the_loop)
        return response

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        log.append(message["type"])

    asyncio.run(app(scope(), receive, send))
    assert log == [
        "http.response.start", "http.response.body", "async", "sync", "async"]
    log.clear()
    asyncio.run(app(scope(type="websocket", path="/chat"), receive, send))
    assert log == ["websocket.accept", "talk", "websocket.close", "async"]


def scope(**values):
    return {
        "type": "http", "method": "GET", "path": "/", "query_string": b"",
        "headers": [(b"host", b"test")], "server": ("test", 80), **values}


def test_client_leaves_a_stream(app, view):
    """The services of the stream are closed at once, and told about it."""
    log = []
    log_service(app, log)

    @view
    async def events(request):
        services = request.services.registry

        async def blocks():
            async with request.bind(services):
                await request.aget(Work)
                yield b"first"
                await asyncio.sleep(3600)

        return Response(200, blocks())

    async def main():
        received = asyncio.Event()

        async def receive():
            await received.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message.get("body") == b"first":
                received.set()

        await asyncio.wait_for(app(scope(), receive, send), 5)

    asyncio.run(main())
    assert log == ["CancelledError"]


def test_client_leaves_before_the_end_of_the_body(app, view):
    log, sent = [], []
    log_service(app, log)

    @view
    @ondemand
    async def post(work: Work, data: Data):
        return Response(200)

    messages = iter([
        {"type": "http.request", "body": b"[", "more_body": True},
        {"type": "http.disconnect"}])

    async def receive():
        return next(messages)

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope(method="POST", headers=[
        (b"host", b"test"), (b"content-type", b"application/json")
    ]), receive, send))
    assert log == ["ClientDisconnected"] and sent == []


def test_cancelled_sync_view(app, view):
    """Its services are not closed while its thread still uses them."""
    log, started = [], threading.Event()
    log_service(app, log, sync=True)

    @view
    def slow(request):
        request.get(Work)
        started.set()
        threading.Event().wait(0.2)
        log.append("view finished")
        return Response(200)

    async def main():
        async def nothing(*args):
            await asyncio.sleep(3600)

        task = asyncio.create_task(app(scope(), nothing, nothing))
        await asyncio.to_thread(started.wait)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    assert log == ["view finished", "CancelledError"]


def call_together(app, count):
    """Many requests at the same time, with a single thread in asyncio."""
    async def main():
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(1))
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test") as client:
            return await asyncio.gather(
                *(client.get("/") for _ in range(count)))
    return {response.status_code for response in asyncio.run(main())}


@pytest.mark.parametrize("is_async", [False, True])
def test_closing_while_threads_wait(app, view, is_async):
    """What a request holds is given back, even if all the threads want it."""
    connection = threading.Semaphore(1)

    @contextmanager
    def work():
        if not connection.acquire(timeout=0.5):
            raise RuntimeError("No connection was given back.")
        try:
            yield Work()
        finally:
            connection.release()

    app.services.register_factory(Work, work)

    def use(request):
        request.get(Work)
        return Response(200)

    async def async_use(request):
        return await in_thread(use, request)

    view(async_use if is_async else use)
    # More than the threads of the views.
    assert call_together(app, 50) == {200}


def test_sync_view_waits_for_a_thread(app, view):
    """Its async service needs a thread, while the views wait for it."""
    async def work():
        working = asyncio.create_task(in_thread(Work))
        done, _ = await asyncio.wait((working,), timeout=2)
        assert done, "There was no thread left."
        return working.result()

    app.services.register_factory(Work, work)

    @view
    def use(request):
        request.get(Work)
        return Response(200)

    assert call_together(app, 5) == {200}


def test_the_other_resolvers():
    """Those of wolf work too, with `as_async` at the end of the pipeline."""
    from wolfsgi.core.resolvers.traversing import (
        PublicationRoot, TraversingResolver)

    app = Application(resolver=TraversingResolver())
    app.services.register_value(PublicationRoot, PublicationRoot())

    @app.resolver.views.register(PublicationRoot, "/", pipeline=[as_async])
    def view(request, *, context):
        return Response(200, type(context).__name__)

    @app.resolver.views.register(PublicationRoot, "/async")
    async def async_view(request, *, context):
        return Response(200, "async")

    assert call(app).text == "PublicationRoot"
    assert call(app, path="/async").text == "async"


def test_json(app, view):
    register = app.resolver.router.register

    @register("/async")
    @responds(formats.JSON)
    @ondemand
    async def async_view(request: Request):
        return {"path": request.path}

    @register("/sync")
    @responds(formats.JSON)
    def sync_view(request):
        return [1]

    @register("/response")
    @responds(formats.JSON)
    async def response(request):
        return Response(204)

    @register("/unknown")
    @responds(formats.JSON)
    async def unknown(request):
        return "text"

    assert call(app, path="/async").json() == {"path": "/async"}
    assert call(app, path="/sync").json() == [1]
    assert call(app, path="/response").status_code == 204
    assert call(app, path="/unknown").status_code == 500


def test_without_a_format(app):
    register = app.resolver.router.register

    @register("/async", methods=["DELETE"])
    @responds(None, status=204)
    async def async_view(request) -> None:
        """Nothing to answer."""

    @register("/sync", methods=["DELETE"])
    @responds(None, status=204)
    def sync_view(request) -> None:
        """Nothing to answer."""

    @register("/wrong", methods=["DELETE"])
    @responds(None, status=204)
    async def wrong(request):
        return {"name": "Ana"}

    for path in ("/async", "/sync"):
        response = call(app, "DELETE", path=path)
        assert (response.status_code, response.content) == (204, b"")
        assert "content-type" not in response.headers
    assert call(app, "DELETE", path="/wrong").status_code == 500


def test_raw_streams(app):
    """An async generator, or an ordinary one: both are sent as they come."""
    register = app.resolver.router.register

    async def async_rows():
        for number in range(3):
            yield f"{number}\n".encode()

    @register("/async")
    @responds(formats.Raw, content_type="text/csv")
    async def async_view(request):
        return async_rows()

    @register("/sync")
    @responds(formats.Raw, content_type="text/csv")
    def sync_view(request):
        return (f"{number}\n".encode() for number in range(3))

    for path in ("/async", "/sync"):
        response = call(app, path=path)
        assert response.text == "0\n1\n2\n"
        assert response.headers["content-type"] == "text/csv"


def test_cors():
    policy = CORSPolicy(origin="https://app.test", allow_headers=["X-Key"])
    app = Application(middlewares=(CORS(policy=policy),))

    @app.resolver.router.register("/")
    async def view(request):
        return Response(200)

    @app.resolver.router.register("/fail")
    async def fail(request):
        raise RuntimeError()

    # The browser hides from the script an error without these headers.
    for path, status in (("/", 200), ("/unknown", 404), ("/fail", 500)):
        response = call(app, path=path)
        assert response.status_code == status
        assert response.headers[
            "access-control-allow-origin"] == "https://app.test"

    preflight = call(app, "OPTIONS", headers={
        "Origin": "https://app.test", "Access-Control-Request-Method": "PUT"})
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-methods"] == "PUT"
    assert preflight.headers["access-control-allow-headers"] == "X-Key"


@pytest.mark.parametrize("middleware, open_path, closed_path", (
    (NoAnonymous(allowed_urls={"/open"}), "/open/x", "/x"),
    (Protected(protected_urls={"/closed"}), "/x", "/closed/x"),
))
def test_authorization(middleware, open_path, closed_path):
    app = Application(middlewares=(middleware,))

    async def user(svcs_container):
        request = svcs_container.get(Request)
        await asyncio.sleep(0)
        authorization = request.headers.authorization
        return authorization and authorization.credentials

    app.services.register_factory(User, user)

    async def view(request):
        return Response(200)

    for path in (open_path, closed_path):
        app.resolver.router.register(path)(view)

    assert call(app, path=open_path).status_code == 200
    refused = call(app, path=closed_path)
    assert refused.status_code == 401
    assert refused.headers["www-authenticate"] == "Bearer"
    assert call(app, path=closed_path, headers={
        "Authorization": "Bearer key"}).status_code == 200


@pytest.mark.parametrize("middleware", (
    NoAnonymous(challenge='Basic realm="Heroes"'),
    Protected(protected_urls={"/"}, challenge='Basic realm="Heroes"'),
))
def test_basic(middleware):
    """The action of the documentation of `wolfsgi.wsgi`, as it is."""

    class BasicPreflight(SourceAction):
        __protocols__ = (Preflight,)

        def preflight(self, request):
            sent = request.headers.authorization
            if sent is None or sent.scheme != "basic":
                return None
            username, password = BasicAuthParams.from_string(sent.credentials)
            return self.source[Challenge].challenge(
                {"username": username, "password": password})

    app = Application(middlewares=(middleware,))
    app.use(BaseAuthenticator(sources={"staff": DictSource(
        {"ana": {"password": "sécret:"}}, title="", description="",
        actions=(Login, BasicPreflight))}))

    @app.resolver.router.register("/")
    async def whoami(request):
        return Response(200, (await request.aget(User)).id)

    def answer(credentials):
        sent = b64encode(credentials.encode()).decode()
        return call(app, headers={"Authorization": f"Basic {sent}"})

    refused = call(app)
    assert refused.status_code == 401
    assert refused.headers["www-authenticate"] == 'Basic realm="Heroes"'
    assert answer("ana:wrong").status_code == 401
    assert answer("bob:sécret:").status_code == 401
    assert answer("ana:sécret:").text == "ana"
    assert answer("ana").status_code == 400


@pytest.mark.parametrize("origins, origin, accepted", (
    ((), None, True),
    ((), "http://test", True),
    ((), "https://TEST", True),
    ((), "http://test:81", False),
    ((), "http://evil.test", False),
    ((), "null", False),
    (("https://app.test",), "https://app.test", True),
    (("https://app.test",), "http://app.test", False),
    (("*",), "http://evil.test", True),
))
def test_websocket_origin(app, origins, origin, accepted):
    @app.resolver.router.register("/")
    async def chat(request):
        async def talk(socket):
            pass
        return WebSocketResponse(talk, origins=origins)

    headers = [(b"host", b"test")]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message["type"])

    asyncio.run(app(
        scope(type="websocket", headers=headers), receive, send))
    assert sent == (
        ["websocket.accept"] if accepted else []) + ["websocket.close"]


@pytest.mark.parametrize("kind", ("function", "context manager", "generator"))
def test_async_service_in_a_sync_view(app, view, kind):
    if kind == "function":
        async def work():
            return Work()
    else:
        async def work():
            yield Work()
        if kind == "context manager":
            work = asynccontextmanager(work)

    app.services.register_factory(Work, work)

    @view
    @ondemand
    def sync_view(request: Request, work: Work):
        assert request.get(Work) is work
        return Response(200)

    assert call(app).status_code == 200


class Visitor(User):

    def __init__(self, id):
        self.id = id


class SyncActions(SourceAction):
    __protocols__ = (Challenge, Getter, Preflight)

    def check_place(self):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()

    def preflight(self, request):
        self.check_place()
        key = request.headers.get("X-Key")
        return key and Visitor(key)

    def challenge(self, credentials):
        self.check_place()
        if credentials.get("password") == "secret":
            return Visitor(credentials["name"])

    def get(self, uid):
        self.check_place()
        # Its request is given to the source, as in wolf.
        assert self.source.bindings["request"].get(Request)
        return Visitor(uid)


class AsyncActions(SyncActions):

    def check_place(self):
        assert asyncio.get_running_loop()

    async def preflight(self, request):
        return super().preflight(request)

    async def challenge(self, credentials):
        return super().challenge(credentials)

    async def get(self, uid):
        return super().get(uid)


@pytest.mark.parametrize("make_store", (MemoryStore, redis_store))
@pytest.mark.parametrize("actions", (SyncActions, AsyncActions))
async def test_authenticator(actions, make_store):
    app = Application(middlewares=(
        HTTPSession(store=make_store(), secret="s", salt="s", secure=False),
        NoAnonymous(allowed_urls={"/login"})))
    source = Source(
        title="", description="", usertype=Visitor, actions=[actions])
    authenticator = SessionAuthenticator(
        user_key="user", sources={"test": source})
    app.use(authenticator)
    register = app.resolver.router.register

    @register("/login", methods=["POST"])
    @ondemand
    async def login(request: Request, data: Data):
        source_id, user = await authenticator.challenge(request, data.json)
        if user is None:
            raise HTTPError(401)
        authenticator.remember(request, source_id, user)
        assert await request.aget(User) is user
        return Response(204)

    @register("/logout", methods=["POST"])
    async def logout(request):
        authenticator.forget(request)
        return Response(204)

    @register("/me")
    @ondemand
    async def me(user: User):
        return Response(200, user.id)

    @register("/sync")
    @ondemand
    def sync_me(user: User):
        return Response(200, user.id)

    async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test") as client:
        async def status(path, **data):
            return (await client.post(path, json=data)).status_code

        assert (await client.get("/me")).status_code == 401
        assert (await client.get(
            "/me", headers={"X-Key": "bob"})).text == "bob"
        assert await status("/login", name="ana", password="no") == 401
        assert await status("/login", name="ana", password="secret") == 204
        before = client.cookies["sid"]
        assert (await client.get("/me")).text == "ana"
        assert (await client.get("/sync")).text == "ana"
        assert await status("/logout") == 204
        assert client.cookies["sid"] != before
        assert (await client.get("/me")).status_code == 401


def test_responds_twice():
    async def view(request):
        return {}

    for func in (view, lambda request: {}):
        as_json = responds(formats.JSON)(func)
        with pytest.warns(
                UserWarning, match="already has a @responds") as told:
            responds(formats.CSV)(as_json)
        assert told[0].filename == __file__
