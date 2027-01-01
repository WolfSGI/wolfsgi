import asyncio
import pytest
from kettu.exceptions import ParsingException
from kettu.proxy import TrustedProxies
from wolfsgi.asgi import Response, Application, Mapping
from wolfsgi.asgi.hosts import TrustedHosts
from wolfsgi.asgi.proxy import ProxyMiddleware


def scope(path="/", *, headers=(), **values):
    return {
        "type": "http", "method": "GET", "path": path, "query_string": b"",
        "headers": [(b"host", b"test"), *headers],
        "server": ("test", 80), "client": ("10.0.0.1", 5000),
        "scheme": "http", **values}


def call(app, given):
    """The messages that the application sends."""
    sent = []

    async def receive():
        if given["type"] == "websocket":
            return {"type": "websocket.connect"}
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(given, receive, send))
    return sent


def status(app, given):
    return call(app, given)[0].get("status")


class Recorder:
    """An application that keeps the scopes it receives."""

    def __init__(self):
        self.scopes = []

    async def __call__(self, scope, receive, send):
        self.scopes.append(scope)

    def last(self, *names):
        return tuple(self.scopes[-1].get(name) for name in names)


@pytest.mark.parametrize("path, root_path, expected", (
    ("/m", "", ("/m", "/m")),
    ("/m/", "", ("/m/", "/m")),
    ("/m/a/", "", ("/m/a/", "/m")),
    ("/m//a", "", ("/m//a", "/m")),
    ("/m/a", "/site", ("/site/m/a", "/site/m")),
    ("/site/m/a", "/site", ("/site/m/a", "/site/m")),
    ("/m/é", "", ("/m/é", "/m")),
    # The path is only normalized when the mount is not at its start.
    ("//m/a/", "", ("/m/a", "/m")),
    ("/./m/é", "", ("/m/é", "/m")),
    ("//m/a", "/site", ("/site/m/a", "/site/m")),
))
def test_mounted_path(path, root_path, expected):
    mounted = Recorder()
    given = scope(path, root_path=root_path)
    before = dict(given)
    call(Mapping({"m": mounted}), given)
    assert mounted.last("path", "root_path") == expected
    assert given == before


def test_longest_mount():
    root, shop, admin = Recorder(), Recorder(), Recorder()
    mapping = Mapping({"/": root, "/shop": shop, "/shop/admin/": admin})
    for path, app, root_path in (
        ("/", root, ""),
        ("/shopping", root, ""),
        ("/shop/administration", shop, "/shop"),
        ("/shop/admin/a", admin, "/shop/admin"),
    ):
        call(mapping, scope(path))
        assert app.last("path", "root_path") == (path, root_path)


@pytest.mark.parametrize("path", (
    "/a/private/x", "//a/private/x", "/./a/private/x",
    "/a//private/x", "/a/./private/x"))
@pytest.mark.parametrize("nested", (True, False))
def test_mount_is_not_avoided(path, nested):
    """The others would see "/a/private/x" in `request.path`."""
    other, private = Recorder(), Recorder()
    if nested:
        inner = Mapping({"/": other, "/private": private})
        mapping = Mapping({"/": other, "/a": inner})
    else:
        mapping = Mapping({"/": other, "/a": other, "/a/private": private})
    call(mapping, scope(path))
    assert other.scopes == []
    assert private.last("path", "root_path") == ("/a/private/x", "/a/private")


def test_unknown_mount():
    mapping = Mapping({"/m": Recorder()})
    assert status(mapping, scope("/other")) == 404
    sent = call(mapping, scope("/other", type="websocket"))
    assert [message["type"] for message in sent] == ["websocket.close"]


def make_app(text):
    app = Application()

    @app.resolver.router.register("/page")
    async def page(request):
        return Response(200, f"{text} {request.uri()}")

    return app


def test_sinks():
    """They answer first, without the request nor the middlewares."""
    app, inner = make_app("outer"), make_app("inner")
    app.sinks["/inner"] = Mapping({"/deep": inner})
    seen = []
    app.events.lifecycle.on_request.connect(
        lambda sender, request: seen.append(request.path), weak=False)

    def text(path):
        return call(app, scope(path))[1]["body"].decode()

    assert text("/page") == "outer http://test/page"
    assert text("/inner/deep/page") == "inner http://test/inner/deep/page"
    assert status(app, scope("/inner/page")) == 404
    assert seen == ["/page"]


class Mounted:
    """An application with a lifespan, that tells what happens to it."""

    def __init__(self, name, log, fails=None):
        self.name = name
        self.log = log
        self.fails = fails

    async def __call__(self, scope, receive, send):
        if scope["type"] != "lifespan":
            self.log.append((self.name, scope["state"]))
            return
        assert (await receive())["type"] == "lifespan.startup"
        task = asyncio.current_task()
        if self.fails == "startup":
            await send({
                "type": "lifespan.startup.failed", "message": "no database"})
            raise RuntimeError("no database")
        self.log.append(f"{self.name} started")
        scope["state"]["name"] = self.name
        await send({"type": "lifespan.startup.complete"})
        assert (await receive())["type"] == "lifespan.shutdown"
        assert asyncio.current_task() is task
        if self.fails == "shutdown":
            raise RuntimeError("still busy")
        self.log.append(f"{self.name} stopped")
        await send({"type": "lifespan.shutdown.complete"})


def run_lifespan(app, *scopes):
    """What the server is told, with some requests in between."""
    sent = []

    async def main():
        started, over = asyncio.Event(), asyncio.Event()
        messages = iter(("startup", "shutdown"))

        async def receive():
            kind = next(messages)
            if kind == "shutdown":
                started.set()
                await over.wait()
            return {"type": f"lifespan.{kind}"}

        async def send(message):
            sent.append(message)

        async def nothing(*args):
            pass

        serving = asyncio.create_task(app(
            {"type": "lifespan", "asgi": {}, "state": {}}, receive, send))
        waiting = asyncio.create_task(started.wait())
        await asyncio.wait(
            (serving, waiting), return_when=asyncio.FIRST_COMPLETED)
        waiting.cancel()
        for given in scopes:
            await app(given, nothing, nothing)
        over.set()
        await asyncio.wait_for(serving, 5)
        assert asyncio.all_tasks() <= {asyncio.current_task(), waiting}

    asyncio.run(main())
    return sent


COMPLETE = ["lifespan.startup.complete", "lifespan.shutdown.complete"]


def log_outer(log):
    app = Application()
    app.events.lifecycle.on_init.connect(
        lambda sender: log.append("outer started"), weak=False)
    app.services.register_value(
        int, 1, on_registry_close=lambda: log.append("outer stopped"))
    return app


def test_mounted_lifespan():
    log = []
    app, one, two = log_outer(log), Mounted("one", log), Mounted("two", log)
    app.sinks["/one"] = app.sinks["/again"] = one
    app.sinks["/deep"] = Mapping({"/two": two})

    # Behind these two, it is the same.
    outside = ProxyMiddleware(TrustedHosts(app, hosts=("test",)))
    sent = run_lifespan(
        outside, scope("/one"), scope("/again"), scope("/deep/two"))
    assert [message["type"] for message in sent] == COMPLETE
    assert log == [
        "outer started", "one started", "two started",
        # Each one has its own state.
        ("one", {"name": "one"}), ("one", {"name": "one"}),
        ("two", {"name": "two"}),
        "two stopped", "one stopped", "outer stopped"]


def test_mounted_wolf_lifespan():
    log = []
    app = Application()
    app.sinks["/inner"] = log_outer(log)
    assert [message["type"] for message in run_lifespan(app)] == COMPLETE
    assert log == ["outer started", "outer stopped"]


async def refuse_lifespan(scope, receive, send):
    raise ValueError("Only http is known.")


async def ignore_lifespan(scope, receive, send):
    pass


@pytest.mark.parametrize("without", (refuse_lifespan, ignore_lifespan))
def test_mounted_without_lifespan(without):
    """The norm allows it: the others are started."""
    log = []
    app = Application()
    app.sinks["/without"] = without
    app.sinks["/one"] = Mounted("one", log)
    assert [message["type"] for message in run_lifespan(app)] == COMPLETE
    assert log == ["one started", "one stopped"]


def test_mounted_startup_failure():
    """The server is told, and what was started is stopped."""
    log = []
    app = log_outer(log)
    app.sinks["/one"] = Mounted("one", log)
    app.sinks["/deep"] = Mapping({"/two": Mounted("two", log, "startup")})
    app.sinks["/three"] = Mounted("three", log)
    [failure] = run_lifespan(app)
    assert failure["type"] == "lifespan.startup.failed"
    assert "no database" in failure["message"]
    assert log == [
        "outer started", "one started", "one stopped", "outer stopped"]


def test_mounted_shutdown_failure():
    log = []
    app = log_outer(log)
    app.sinks["/one"] = Mounted("one", log)
    app.sinks["/two"] = Mounted("two", log, "shutdown")
    assert [message["type"] for message in run_lifespan(app)] == COMPLETE
    assert log[-2:] == ["one stopped", "outer stopped"]


@pytest.mark.parametrize("host, expected", (
    (b"example.com", None),
    (b"Example.COM:8080", None),
    (b"www.example.org", None),
    (b"www.example.com", 400),
    (b"evil.test", 400),
    (b"example.com@evil.test", 400),
))
def test_trusted_hosts(host, expected):
    app = Recorder()
    trusted = TrustedHosts(app, hosts=("example.com", ".example.org"))
    given = scope(headers=())
    given["headers"] = [(b"host", host)]
    sent = call(trusted, given)
    assert (sent[0]["status"] if sent else None) == expected
    assert len(app.scopes) == (expected is None)

    sent = call(trusted, {**given, "type": "websocket"})
    assert [message["type"] for message in sent] == (
        ["websocket.close"] if expected else [])


def test_trusted_host_without_header():
    """The name of the server is used in the URLs: it is the one checked."""
    app = TrustedHosts(Recorder(), hosts=("test",))
    given = scope()
    given["headers"] = []
    assert call(app, given) == []
    assert status(app, {**given, "server": ("backend", 80)}) == 400
    assert status(app, {**given, "server": None}) == 400


def test_errors_of_the_application_are_left_to_it():
    async def fail(scope, receive, send):
        raise ParsingException("Not about the host.")

    with pytest.raises(ParsingException):
        call(TrustedHosts(fail, hosts=("test",)), scope())


ALL = TrustedProxies(x_host=1, x_port=1, x_prefix=1)


def forward(app, given=None, **values):
    given = given or scope("/page")
    given["headers"] += [
        (f"x-forwarded-{name}".encode(), value.encode())
        for name, value in values.items()]
    before = {**given, "headers": list(given["headers"])}
    sent = call(app, given)
    assert given == before
    return sent


@pytest.mark.parametrize("headers, uri", (
    ({}, "http://test/page"),
    ({"host": "example.com"}, "http://example.com/page"),
    ({"host": "example.com", "proto": "https"}, "https://example.com/page"),
    ({"host": "example.com:81"}, "http://example.com:81/page"),
    ({"host": "example.com:81", "port": "82"}, "http://example.com:82/page"),
    ({"host": "[::1]", "port": "82"}, "http://[::1]:82/page"),
    ({"host": "example.com", "proto": "https", "port": "443"},
     "https://example.com/page"),
    ({"port": "83"}, "http://test:83/page"),
    ({"prefix": "/site"}, "http://test/site/page"),
    ({"prefix": "/site/"}, "http://test/site/page"),
    ({"prefix": "/page"}, "http://test/page/page"),
    ({"prefix": "/"}, "http://test/page"),
    ({"host": "evil.test, example.com"}, "http://example.com/page"),
))
def test_proxy_uri(headers, uri):
    sent = forward(ProxyMiddleware(make_app(""), ALL), **headers)
    assert sent[1]["body"].decode() == f" {uri}"


def test_proxy_default():
    """The client could send the headers that the proxy doesn't set."""
    app = Recorder()
    forward(ProxyMiddleware(app), scope("/page", raw_path=b"/page"), **{
        "for": "1.1.1.1", "proto": "https", "host": "evil.com",
        "port": "82", "prefix": "/evil"})
    assert app.last("client", "scheme", "path", "raw_path") == (
        ("1.1.1.1", 0), "https", "/page", b"/page")
    headers, = app.last("headers")
    assert [value for name, value in headers if name == b"host"] == [b"test"]


def test_proxy_scope():
    app = Recorder()
    proxy = ProxyMiddleware(app, ALL)
    given = scope("/m/é", raw_path=b"/m/%C3%A9")
    values = {"for": "1.1.1.1, 2.2.2.2", "prefix": "/site"}
    forward(proxy, given, **values)
    assert app.last("client", "path", "raw_path", "root_path") == (
        ("2.2.2.2", 0), "/site/m/é", b"/site/m/%C3%A9", "/site")
    canonical, = app.last("proxymiddleware.canonical")
    assert canonical["client"] == ("10.0.0.1", 5000)
    assert canonical["path"] == "/m/é"

    forward(ProxyMiddleware(app, TrustedProxies(x_for=2)), **values)
    assert app.last("client") == (("1.1.1.1", 0),)
    forward(ProxyMiddleware(app, TrustedProxies(x_for=0)), **values)
    assert app.last("client") == (("10.0.0.1", 5000),)


@pytest.mark.parametrize("proto", ("https", "wss"))
def test_proxy_websocket(proto):
    app = Recorder()
    forward(ProxyMiddleware(app), scope(type="websocket"), proto=proto)
    assert app.last("scheme") == ("wss",)


def test_proxy_then_mount():
    mounted = Recorder()
    app = ProxyMiddleware(Mapping({"/m": mounted}), ALL)
    forward(app, scope("/m/a"), prefix="/site")
    assert mounted.last("path", "root_path") == ("/site/m/a", "/site/m")


def test_proxy_then_trusted_hosts():
    """The host that the proxy gives is the one checked."""
    app = ProxyMiddleware(
        TrustedHosts(Recorder(), hosts=("example.com",)), ALL)
    assert forward(app, host="example.com") == []
    assert forward(app, host="evil.test")[0]["status"] == 400
    assert forward(app, host="a@example.com")[0]["status"] == 400
