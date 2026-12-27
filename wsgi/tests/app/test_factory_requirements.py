"""The factories of traject have requirements, as the views do."""
import pytest
from dataclasses import dataclass
from webtest import TestApp
from wolfsgi.core.resolvers.traject import TrajectResolver
from wolfsgi.wsgi import Application, Response


@dataclass(frozen=True)
class Is:
    expected: object

    def matches(self, value):
        return value == self.expected


class Folder:
    name = "folder"


class Archive(Folder):
    name = "archive"


def set_kind(handler):
    def middleware(request):
        if kind := request.environ.get("HTTP_X_KIND"):
            request.extra["kind"] = kind
        return handler(request)
    return middleware


@pytest.fixture
def app():
    app = Application(resolver=TrajectResolver(), middlewares=(set_kind,))

    @app.resolver.views.register(Folder, "/")
    def view(request, *, context):
        return Response.html(context.name)

    return app


def get_folder(request, root) -> Folder:
    return Folder()


def get_archive(request, root) -> Archive:
    return Archive()


def test_value_of_a_middleware(app):
    register = app.resolver.contexts.register
    register(Application, "/x", requirements={"kind": Is("a")})(get_archive)
    client = TestApp(app)
    assert client.get("/x", headers={"X-Kind": "a"}).text == "archive"
    client.get("/x", headers={"X-Kind": "b"}, status=404)
    client.get("/x", status=404)


def test_two_factories_for_a_path(app):
    register = app.resolver.contexts.register
    register(Application, "/x")(get_folder)
    register(Application, "/x", requirements={"kind": Is("a")})(get_archive)
    client = TestApp(app)
    assert client.get("/x", headers={"X-Kind": "a"}).text == "archive"
    assert client.get("/x").text == "folder"


def test_value_of_a_previous_factory(app):
    contexts = app.resolver.contexts

    @contexts.register(Application, "/folders/{kind}")
    def get_parent(request, root, *, kind) -> Folder:
        request.extra["kind"] = kind
        return Folder()

    contexts.register(
        Folder, "/child", requirements={"kind": Is("a")})(get_archive)
    client = TestApp(app)
    assert client.get("/folders/a/child").text == "archive"
    client.get("/folders/b/child", status=404)


def test_shorter_path_after_a_refusal(app):
    """A refused factory leaves the path to the others, and to the views."""
    app.resolver.contexts.register(Application, "/x")(get_folder)
    app.resolver.contexts.register(
        Application, "/x/y", requirements={"kind": Is("a")})(get_archive)

    @app.resolver.views.register(Folder, "/y")
    def view_y(request, *, context):
        return Response.html(f"y of {context.name}")

    client = TestApp(app)
    assert client.get("/x/y").text == "y of folder"
    assert client.get("/x/y", headers={"X-Kind": "a"}).text == "archive"
