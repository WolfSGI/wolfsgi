"""The same condition on a route, in a `ComposedPage` and on a slot."""
from dataclasses import dataclass
import pytest
from authsources.identity import User
from prejudice import ConstraintError, HTTPConstraintError, When
from webtest import TestApp
from wolfsgi.core.decorators import ondemand
from wolfsgi.wsgi import Application
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.composed import ComposedPage
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI
from wolfsgi.wsgi.request import Request


FORBIDDEN = HTTPConstraintError("Not yours.", status=403)


def is_owner(request):
    return request.environ.get("REMOTE_USER") != "couser"


@dataclass(frozen=True)
class enabled:
    name: str

    def __call__(self, request):
        return self.name in request.environ.get("enabled", "")


@responds(formats.HTML)
def list_cousers(request):
    return "[cousers]"


class Profile(ComposedPage):

    def render(self, request, sections, *, context=None):
        return "".join(
            f"{section.title}|{section.icon}|{section.description}\n"
            for section in sections)


def create_client(templates, condition, **environ):
    (templates / "menu.pt").write_text(
        '<p tal:content="structure slot:menu" />')
    app = Application()
    ui = UI(templates=Templates(templates))
    app.use(ui)
    route = app.resolver.router.register
    requirements = {"request": condition}

    route("/cousers", requirements=requirements)(list_cousers)

    profile = Profile(show_all=True)
    profile.register(
        ..., name="cousers", title="Co-users", icon="ph-users",
        description="Yours", conditions=(condition,))(list_cousers)
    route("/profile")(profile)

    @ui.slots.register(..., name="menu", conditions=(condition,))
    def menu(request, *, view, context, items):
        return "[slot]"

    @ui.layouts.register(..., name="")
    def layout(request, *, view, context, name, content):
        return content

    @route("/slot")
    @responds(formats.HTML)
    @renderer(template="menu")
    def show_slot(request):
        return {}

    return TestApp(app, extra_environ=environ)


@pytest.mark.parametrize("options, status", (
    ({}, 404),
    ({"error": ConstraintError("No status.")}, 404),
    ({"error": FORBIDDEN}, 403)))
def test_same_condition(tmp_path, options, status):
    condition = When(enabled("cousers"), is_owner, **options)

    client = create_client(tmp_path, condition, enabled="cousers")
    assert "[cousers]" in client.get("/cousers")
    assert client.get("/profile").text == "Co-users|ph-users|Yours\n"
    client.get("/profile?page=cousers", status=200)
    assert "[slot]" in client.get("/slot")

    for environ in ({}, {"enabled": "cousers", "REMOTE_USER": "couser"}):
        client = create_client(tmp_path, condition, **environ)
        client.get("/cousers", status=status)
        assert client.get("/profile").text == ""
        # The page doesn't have it: the `error` is for the routes.
        client.get("/profile?page=cousers", status=404)
        assert "[slot]" not in client.get("/slot")


def test_other_views_are_tried_first():
    """The error is for the requests that all the views of the path refuse."""
    def is_admin(request):
        return request.environ.get("REMOTE_USER") == "admin"

    def show(name):
        return responds(formats.HTML)(lambda request: name)

    app = Application()
    route = app.resolver.router.register
    route("/x", requirements={
        "request": When(enabled("cousers"), error=FORBIDDEN)})(show("first"))
    route("/x", requirements={
        "request": When(is_admin, error=FORBIDDEN)})(show("second"))

    client = TestApp(app)
    first = client.get("/x", extra_environ={"enabled": "cousers"})
    assert first.text == "first"
    second = client.get("/x", extra_environ={"REMOTE_USER": "admin"})
    assert second.text == "second"
    assert client.get("/x", status=403).text == "Not yours."

    # A view without requirements is for all the others.
    route("/x")(show("third"))
    assert client.get("/x").text == "third"


def test_identical_routes():
    router = Application().resolver.router

    def register(name):
        router.register("/x", requirements={
            "request": When(enabled(name), is_owner)})(list_cousers)

    register("cousers")
    register("others")
    with pytest.raises(ValueError):
        register("cousers")


def test_user(tmp_path):
    """A condition on the service `User`, only loaded if one asks for it."""
    loaded = []

    def find_user(svcs_container):
        name = svcs_container.get(Request).environ.get("REMOTE_USER")
        loaded.append(name)
        return name

    @ondemand
    def is_ana(user: User):
        return user == "ana"

    for name, status in (("ana", 200), ("bob", 404), (None, 404)):
        client = create_client(
            tmp_path, When(is_ana), **({"REMOTE_USER": name} if name else {}))
        client.app.services.register_factory(User, find_user)

        for url in ("/cousers", "/profile?page=cousers"):
            client.get(url, status=status)
            assert loaded == [name]
            loaded.clear()
        assert ("Co-users" in client.get("/profile")) is (status == 200)
        assert ("[slot]" in client.get("/slot")) is (status == 200)

        client.app.resolver.router.register("/open")(list_cousers)
        loaded.clear()
        client.get("/open")
        assert loaded == []
