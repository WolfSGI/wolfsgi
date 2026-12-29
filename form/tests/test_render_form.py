import colander
import pytest
from http_session import Session
from prejudice.errors import ConstraintError
from webtest import TestApp
from wolfsgi.form import TOTPCSRF, Form, trigger
from wolfsgi.form.wizard import Step, Wizard
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering import renderer
from wolfsgi.wsgi.rendering.templates import Templates
from wolfsgi.wsgi.rendering.ui import UI


BUTTON = {"save": "__trigger__"}


class Names(colander.Schema):
    name = colander.SchemaNode(colander.String())
    city = colander.SchemaNode(colander.String())


def is_admin(request, view, context):
    assert isinstance(view, Form)
    if "admin" not in request.query:
        raise ConstraintError("Not an admin.")


class Edit(Form):

    def get_schema(self, request, *, context=None):
        return Names()

    def get_appstruct(self, request, *, context=None):
        return {"name": "ana"}

    @trigger(name="save", title="Save", css="btn-save")
    def save(self, request, data, *, context=None):
        return Response.json(
            self.get_form(request, context=context).validate(data))

    @trigger(name="delete", title="Delete", order=1, conditions=(is_admin,))
    def delete(self, request, data, *, context=None):
        return Response.json("deleted")


class Paged(Edit):

    @renderer(template="page", layout_name=None)
    def render_form(self, request, form, *, context=None):
        return {"form": form.render(), "failed": form.error is not None}


@pytest.fixture
def make_client(tmp_path):
    (tmp_path / "page.pt").write_text(
        "<i>failed: ${failed}</i><div tal:content=\"structure form\" />")

    def make(view, *components):
        ui = UI(templates=Templates(tmp_path))

        @ui.layouts.register(...)
        def layout(request, *, view, context, name, content):
            return f"<main>{content}</main>"

        app = Application()
        app.use(ui, *components)
        app.services.register_value(Session, Session("1", {}, new=True))
        app.resolver.router.register("/")(view)
        return TestApp(app)

    return make


def test_first_values_can_be_incomplete(make_client):
    form = make_client(Edit).get("/").forms[0]
    assert (form["name"].value, form["city"].value) == ("ana", "")


def test_css(make_client):
    page = make_client(Edit).get("/?admin")
    assert "btn-save" in page.html.find("button", value="__trigger__")["class"]


def test_conditions(make_client):
    client = make_client(Edit)
    assert "Delete" not in client.get("/")
    assert "Delete" in client.get("/?admin")
    data = {"delete": "__trigger__"}
    client.post("/", data, status=400)
    assert client.post("/?admin", data).json == "deleted"


def test_template(make_client):
    """The same page, at first, with errors, and when the token expired."""
    client = make_client(Paged)
    client.get("/").mustcontain("<main><i>failed: False</i>", "</main>")
    page = client.post("/", BUTTON)
    page.mustcontain("<main><i>failed: True</i>", "Required")

    client = make_client(Paged, TOTPCSRF(secret="any"))
    client.post("/", BUTTON).mustcontain(
        "<main><i>failed: True</i>", "This form has expired")


def test_template_of_a_wizard(make_client):

    class Steps(Wizard, Paged):
        steps = (Step("one", Names(), title="One"),)

        def render(self, request, sections, *, context=None):
            return f"<nav>{sections[0].title}</nav>{sections[0].content}"

        def conclude(self, request, values, *, context=None):
            return Response.json(values)

    client = make_client(Steps)
    client.get("/").mustcontain("<main><nav>One</nav><i>failed: False</i>")
    client.post("/", BUTTON).mustcontain(
        "<main><nav>One</nav><i>failed: True</i>")
