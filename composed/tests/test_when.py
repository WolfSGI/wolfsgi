"""A `When` as the condition of a view, in a `ComposedPage`."""
import pytest
from authsources.identity import User
from prejudice import ConstraintError, HTTPConstraintError, When
from webtest import TestApp
from wolfsgi.composed import ComposedPage
from wolfsgi.core.decorators import ondemand
from wolfsgi.wsgi import Application, Request
from wolfsgi.wsgi.rendering import formats, responds
from wolfsgi.wsgi.rendering.ui import UI


class Profile(ComposedPage):

    def render(self, request, sections, *, context=None):
        return "".join(
            f"{section.title}|{section.icon}|{section.description}\n"
            for section in sections)


def create_client(condition):
    app = Application()
    ui = UI()
    app.use(ui)

    @ui.layouts.register(..., name="")
    def layout(request, *, view, context, name, content):
        return content

    profile = Profile(show_all=True)

    @profile.register(
        ..., name="cousers", title="Co-users", icon="ph-users",
        description="Yours", conditions=(condition,))
    @responds(formats.HTML)
    def list_cousers(request):
        return "[cousers]"

    app.resolver.router.register("/")(profile)
    return TestApp(app)


@pytest.mark.parametrize("options", (
    {},
    {"error": ConstraintError("No status.")},
    {"error": HTTPConstraintError("Not yours.", status=403)}))
def test_condition(options):
    client = create_client(When(
        lambda request: "enabled" in request.environ,
        lambda request: request.environ.get("REMOTE_USER") != "couser",
        **options))
    for environ in ({}, {"enabled": "yes", "REMOTE_USER": "couser"}):
        assert client.get("/", extra_environ=environ).text == ""
        # The page doesn't have it: the `error` is for the routes.
        client.get("/?page=cousers", extra_environ=environ, status=404)
    client.extra_environ["enabled"] = "yes"
    assert client.get("/").text == "Co-users|ph-users|Yours\n"
    client.get("/?page=cousers", status=200)


def test_user():
    """A condition on the service `User`, only loaded once."""
    loaded = []

    def find_user(svcs_container):
        loaded.append(svcs_container.get(Request).environ["REMOTE_USER"])
        return loaded[-1]

    @ondemand
    def is_ana(user: User):
        return user == "ana"

    client = create_client(When(is_ana))
    client.app.services.register_factory(User, find_user)
    for name, status in (("ana", 200), ("bob", 404)):
        client.extra_environ["REMOTE_USER"] = name
        client.get("/?page=cousers", status=status)
        assert loaded == [name]
        assert ("Co-users" in client.get("/")) is (status == 200)
        loaded.clear()
