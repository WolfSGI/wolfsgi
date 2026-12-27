import asyncio
import operator
import threading
import httpx
import pytest
from kettu.exceptions import HTTPError
from wolfsgi.core.resolvers import routing, traject
from wolfsgi.core.resolvers.traversing import (
    PublicationRoot, TraversingResolver)
from wolfsgi.asgi import Application, Response, Router
from wolfsgi.asgi.traject import (
    ContextRegistry, TrajectResolver, ViewRegistry)


class Folder:
    def __init__(self, uid):
        self.uid = uid


class Document(Folder):
    pass


class Threads(list):
    """Where each function was called: "loop" or "thread"."""

    def note(self):
        self.append(
            "thread" if threading.current_thread().name.startswith("wolf_view")
            else "loop")


@pytest.fixture
def threads():
    return Threads()


def call(app, *paths, method="GET"):
    async def main():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
                transport=transport, base_url="http://test") as client:
            return [await client.request(method, path) for path in paths]
    responses = asyncio.run(main())
    return responses if len(paths) > 1 else responses[0]


def fill(contexts, views, threads):
    """An async and a sync factory, an async and a sync view."""

    @contexts.register(Application, "/folders/{uid}")
    async def get_folder(request, root, *, uid) -> Folder:
        threads.note()
        await asyncio.sleep(0)
        return Folder(uid) if uid != "none" else None

    @contexts.register(Folder, "/documents/{uid}")
    def get_document(request, folder, *, uid) -> Document:
        threads.note()
        if uid == "refused":
            raise HTTPError(403)
        return Document(f"{folder.uid}.{uid}") if uid != "none" else None

    @views.register(Folder, "/", name="view")
    async def view(request, *, context):
        threads.note()
        return Response(200, f"{context.uid} {context.__path__}")

    @views.register(Folder, "/edit", name="edit", methods=["GET", "POST"])
    def edit(request, *, context):
        threads.note()
        return Response(200, request.url_for(context, "edit"))


@pytest.fixture
def app(threads):
    resolver = TrajectResolver()
    fill(resolver.contexts, resolver.views, threads)
    return Application(resolver=resolver)


def test_where_each_one_runs(app, threads):
    assert call(app, "/folders/1").text == "1 /folders/1"
    assert threads == ["loop", "loop"]
    threads.clear()

    response = call(app, "/folders/1/documents/a")
    assert response.text == "1.a /folders/1/documents/a"
    assert threads == ["loop", "thread", "loop"]
    threads.clear()

    response = call(app, "/folders/1/documents/a/edit", method="POST")
    assert response.text == "http://test/folders/1/documents/a/edit"
    assert threads == ["loop", "thread", "thread"]


@pytest.mark.parametrize("path, status", (
    ("/", 404),
    ("/unknown", 404),
    ("/folders/none", 404),
    ("/folders/none/edit", 404),
    ("/folders/1/documents/none", 404),
    ("/folders/1/documents/refused", 403),
    ("/folders/1/unknown", 404),
))
def test_errors(app, path, status):
    assert call(app, path).status_code == status


def test_method_not_allowed(app):
    response = call(app, "/folders/1", method="POST")
    assert response.status_code == 405
    assert response.headers["allow"] == "GET, HEAD"


def test_the_requests_wait_together(app):
    """An async factory that waits doesn't stop the other requests."""
    waiting = []

    @app.resolver.contexts.register(Application, "/together/{uid}")
    async def get(request, root, *, uid) -> Folder:
        waiting.append(uid)
        async with asyncio.timeout(5):
            while len(waiting) < 5:
                await asyncio.sleep(0)
        return Folder(uid)

    async def main():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
                transport=transport, base_url="http://test") as client:
            return await asyncio.gather(*(
                client.get(f"/together/{uid}") for uid in range(5)))

    assert [r.status_code for r in asyncio.run(main())] == [200] * 5


def test_async_services(app):
    class Database:
        folders = {"1": Folder("one")}

    async def database():
        await asyncio.sleep(0)
        return Database()

    app.services.register_factory(Database, database)

    @app.resolver.contexts.register(Application, "/async/{uid}")
    async def get(request, root, *, uid) -> Folder:
        return (await request.aget(Database)).folders.get(uid)

    @app.resolver.contexts.register(Application, "/sync/{uid}")
    def get_sync(request, root, *, uid) -> Folder:
        return request.get(Database).folders.get(uid)

    found, missing, sync = call(app, "/async/1", "/async/2", "/sync/1")
    assert found.text == "one /async/1"
    assert missing.status_code == 404
    assert sync.text == "one /sync/1"


def test_pipeline(app, threads):
    def middleware(handler):
        async def wrapped(*args, **kwargs):
            threads.note()
            return await handler(*args, **kwargs)
        return wrapped

    resolver = app.resolver

    @resolver.contexts.register(
        Application, "/wrapped/{uid}", pipeline=[middleware])
    def get(request, root, *, uid) -> Folder:
        threads.note()
        return Folder(uid)

    @resolver.views.register(Folder, "/wrapped", pipeline=[middleware])
    def view(request, *, context):
        threads.note()
        return Response(200, context.uid)

    assert call(app, "/wrapped/1/wrapped").text == "1"
    assert threads == ["loop", "thread"] * 2
    # What is registered is not changed: a test can call it.
    assert get(None, None, uid="2").uid == "2"


merges = pytest.mark.parametrize("merge", (
    operator.or_, operator.ior, lambda left, right: right | left))


@merges
def test_merging_the_registries_of_wolf(merge, threads):
    """Their `def` functions run in a thread, on whichever side they are."""
    shared, shared_views = traject.ContextRegistry(), traject.ViewRegistry()
    fill(shared, shared_views, threads)
    own, own_views = ContextRegistry(), ViewRegistry()

    @own.register(Document, "/parts/{uid}")
    def get_part(request, document, *, uid) -> Folder:
        return Folder(uid)

    @own_views.register(Document, "/own")
    def own_view(request, *, context):
        return Response(200, "own")

    contexts, views = merge(own, shared), merge(own_views, shared_views)
    assert type(contexts) is ContextRegistry and type(views) is ViewRegistry
    app = Application(
        resolver=TrajectResolver(contexts=contexts, views=views))

    edit, own_page, part = call(
        app, "/folders/1/documents/a/edit", "/folders/1/documents/a/own",
        "/folders/1/documents/a/parts/3")
    assert edit.text == "http://test/folders/1/documents/a/edit"
    assert own_page.text == "own"
    assert part.text == "3 /folders/1/documents/a/parts/3"
    assert threads[:3] == ["loop", "thread", "thread"]
    # The shared ones still give functions that are not awaited.
    matched = shared.match(Folder("1"), "/documents/a", "GET")
    assert matched.component(None, Folder("1"), uid="a").uid == "1.a"


@pytest.mark.parametrize("merge", (operator.or_, operator.ior))
def test_merging_a_resolver_of_wolf(merge, threads):
    shared = traject.TrajectResolver()
    fill(shared.contexts, shared.views, threads)
    resolver = merge(TrajectResolver(), shared)
    assert type(resolver) is TrajectResolver
    # What is registered afterwards is awaited too.
    resolver.views.register(Folder, "/late")(
        lambda request, *, context: Response(200, "late"))
    edit, late = call(
        Application(resolver=resolver),
        "/folders/1/documents/a/edit", "/folders/1/late")
    assert edit.text == "http://test/folders/1/documents/a/edit"
    assert late.text == "late"


@merges
def test_merging_a_router_of_wolf(merge):
    class Json:
        def matches(self, request):
            return "json" in request.headers.get("Accept", "")

    shared = routing.Router()

    @shared.register("/", name="index", requirements={"request": Json()})
    def as_json(request):
        return Response.json([])

    @shared.register("/", priority=-1)
    def index(request):
        return Response(200, request.url_for("index"))

    own = Router()
    own.register("/own")(lambda request: Response(200, "own"))
    router = merge(own, shared)
    assert type(router) is Router

    app = Application()
    app.resolver.router = router
    page, own_page = call(app, "/", "/own")
    assert (page.text, own_page.text) == ("http://test/", "own")
    assert shared.get("/", "GET", extra={}).component is index


@merges
def test_merging_another_type(merge):
    with pytest.raises(TypeError):
        merge(Router(), 1)


def test_views_of_traversing(threads):
    """Only its views are awaited: its consumers stay synchronous."""
    views = ViewRegistry()

    @views.register(PublicationRoot, "/")
    def view(request, *, context):
        threads.note()
        return Response(200, type(context).__name__)

    app = Application(resolver=TraversingResolver(views=views))
    app.services.register_value(PublicationRoot, PublicationRoot())
    assert call(app, "/").text == "PublicationRoot"
    assert threads == ["thread"]


class Is:
    def __init__(self, expected):
        self.expected = expected

    def matches(self, value):
        return value == self.expected


@pytest.mark.parametrize("sync", (True, False))
def test_requirements_of_a_factory(sync):
    """They see what the previous factory gave, even an async one."""
    app = Application(resolver=TrajectResolver())
    contexts = app.resolver.contexts

    @contexts.register(Application, "/folders/{uid}")
    async def get_folder(request, root, *, uid) -> Folder:
        await asyncio.sleep(0)
        request.extra["kind"] = uid
        return Folder(uid)

    if sync:
        def get_document(request, folder) -> Document:
            return Document("sync")
    else:
        async def get_document(request, folder) -> Document:
            return Document("async")

    contexts.register(
        Folder, "/document", requirements={"kind": Is("a")})(get_document)

    @app.resolver.views.register(Folder, "/")
    async def view(request, *, context):
        return Response(200, context.uid)

    found, refused = call(app, "/folders/a/document", "/folders/b/document")
    assert (found.status_code, found.text) == (200, "sync" if sync else "async")
    assert refused.status_code == 404
