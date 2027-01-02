"""A form in a slot, sent to its own route: its errors come back to the page."""
import json
import re
import time
from urllib.parse import quote
import colander
import deform
import pytest
from chameleon_rs.zpt.template import PageTemplate
from http_session.meta import Store
from kettu.exceptions import HTTPError
from webtest import TestApp, Upload
from wolfsgi.composed import ComposedPage
from wolfsgi.core.resolvers.traject import TrajectResolver
from wolfsgi.core.resolvers.traversing import (
    PublicationRoot, TraversingResolver)
from wolfsgi.form import Form, TOTPCSRF, show_form, trigger
from wolfsgi.form.wizard import Step, Wizard
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.middlewares import HTTPSession
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.templates import EXPRESSION_TYPES
from wolfsgi.wsgi.rendering.ui import UI


LAYOUT = PageTemplate(
    "<html><head></head><body>${structure: content}"
    "<aside>${structure: slot:aside}</aside></body></html>",
    expression_types={**PageTemplate.expression_types, **EXPRESSION_TYPES})


class MemoryStore(Store):
    """As JSON, like most of the real ones."""
    TTL = 300

    def __init__(self):
        self.data = {}

    def get(self, sid):
        return json.loads(self.data.get(sid, "{}"))

    def set(self, sid, session):
        self.data[sid] = json.dumps(dict(session))

    def clear(self, sid):
        self.data[sid] = "{}"

    def delete(self, sid):
        self.data.pop(sid, None)


class Newsletter(Form):

    def get_schema(self, request, *, context=None):
        schema = colander.Schema()
        schema.add(colander.SchemaNode(
            colander.String(), name="mail", validator=colander.Email()))
        schema.add(colander.SchemaNode(
            colander.String(), name="password", missing="",
            widget=deform.widget.PasswordWidget()))
        return schema

    @trigger(name="save", title="Save")
    def save(self, request, data, *, context=None):
        form = self.get_form(request, context=context)
        values = form.validate(data)
        if values["mail"] == "known@example.com":
            form["mail"].error = colander.Invalid(
                form["mail"].schema, "Already known.")
            raise deform.ValidationFailure(form, values, form.error)
        return Response.redirect("/thanks")


@responds(formats.HTML)
@renderer
def show_page(request, **arguments):
    return "<h1>Page</h1>"


def create_client(forms, *components, store=None, resolver=None, extra=None):
    """The forms are in the slot of each page, and have their own route."""
    app = Application(**({"resolver": resolver} if resolver else {}))
    if store is not None:
        app.middlewares = (HTTPSession(
            store=store, secret="secret", salt="salt", secure=False, TTL=24 * 3600),)
    ui = UI()
    app.use(ui, *components)

    @ui.layouts.register(..., name="")
    @renderer(template=LAYOUT, layout_name=None)
    def layout(request, *, view, context, name, content):
        return {"content": content}

    @ui.slots.register(..., name="aside")
    def aside(request, *, view, context, items):
        arguments = {} if context is None else {"context": context}
        return "".join(
            show_form(request, form, f"/{name}", name, **arguments)
            for name, form in forms.items() if view is not form)

    views = {"page": show_page, "other": show_page, **forms, **(extra or {})}
    for name, view in views.items():
        if resolver:
            app.resolver.views.register(object, f"/{name}")(view)
        else:
            app.resolver.router.register(f"/{name}")(view)
    return TestApp(app)


@pytest.fixture
def store():
    return MemoryStore()


def submit(page, id="newsletter", button="save", **values):
    form = page.forms[f"form-{id}"]
    for name, value in values.items():
        form[name] = value
    return form.submit(button)


@pytest.mark.parametrize("url", (
    "/page", "/page?q=1&r=%C3%A9", "/page?next=/a?b=c&next=%26", "/page?q=a b"))
def test_errors_come_back_once(store, url):
    client = create_client({"newsletter": Newsletter()}, store=store)
    page = client.get(url)
    answer = submit(page, mail="wrong")
    assert answer.status_int == 303
    page = answer.follow()
    assert page.request.path == "/page" and "<h1>Page</h1>" in page
    assert "Invalid email address" in page
    assert page.forms["form-newsletter"]["mail"].value == "wrong"

    # From there, it can be wrong again, then right.
    page = submit(page, mail="").follow()
    assert "Required" in page
    assert submit(page, mail="me@example.com").location.endswith("/thanks")
    assert "Required" not in client.get(url)


def test_errors_of_the_action(store):
    client = create_client({"newsletter": Newsletter()}, store=store)
    page = submit(client.get("/page"), mail="known@example.com").follow()
    assert "Already known." in page


def test_right_form_and_page(store):
    client = create_client({"a": Newsletter(), "b": Newsletter()}, store=store)
    answer = submit(client.get("/page"), "b", mail="wrong")
    assert "Invalid" not in client.get("/other")
    assert "Invalid" not in client.get("/page?q=1")
    page = answer.follow()
    assert page.forms["form-a"]["mail"].value == ""
    assert page.forms["form-b"]["mail"].value == "wrong"
    ids = re.findall(r'\bid="([^"]+)"', page.text)
    assert len(ids) == len(set(ids))


def test_password_is_not_stored(store):
    client = create_client({"newsletter": Newsletter()}, store=store)
    submit(client.get("/page"), mail="wrong", password="s3cret")
    assert "wrong" in str(store.data) and "s3cret" not in str(store.data)


def test_file_is_not_stored(store):
    """It has to be chosen again."""

    class Send(Newsletter):

        def get_schema(self, request, *, context=None):
            schema = super().get_schema(request, context=context)
            schema.add(colander.SchemaNode(
                deform.FileData(), name="doc", missing=None,
                widget=deform.widget.FileUploadWidget({})))
            return schema

    client = create_client({"send": Send()}, store=store)
    page = submit(client.get("/page"), "send", mail="wrong",
                  upload=Upload("a.txt", b"s3cret")).follow()
    assert "Invalid email" in page and "s3cret" not in str(store.data)


def test_csrf(store, monkeypatch):
    client = create_client(
        {"newsletter": Newsletter()}, TOTPCSRF(secret="any"), store=store)
    page = client.get("/page")
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 3 * 3600)
    page = submit(page, mail="me@example.com").follow()
    assert "This form has expired" in page
    assert page.forms["form-newsletter"]["mail"].value == "me@example.com"
    assert submit(page).location.endswith("/thanks")


def test_at_its_own_route(store):
    client = create_client({"newsletter": Newsletter()}, store=store)
    form = client.get("/newsletter").forms["deform"]
    form["mail"] = "wrong"
    answer = form.submit("save", status=200)
    assert "Invalid email address" in answer and "<h1>" not in answer


@pytest.mark.parametrize("name", ("newsletter", "tabs"))
def test_without_http_session(name):
    """The errors are on the page of the form."""
    client = create_client({name: {
        "newsletter": Newsletter(), "tabs": create_tabs()}[name]})
    id = name if name == "newsletter" else "tabs__b"
    answer = submit(client.get("/page"), id, mail="wrong")
    assert answer.status_int == 200 and answer.request.path == f"/{name}"
    assert "Invalid email address" in answer
    assert submit(
        answer, id, mail="me@example.com").location.endswith("/thanks")


@pytest.mark.parametrize("page", (
    "https://evil.com", "//evil.com", "/\\evil.com", "\\\\evil.com",
    "/\t/evil.com", "@evil.com", ".evil.com", "/a\r\nX-Evil: 1", ""))
def test_never_another_site(store, page):
    client = create_client({"newsletter": Newsletter()}, store=store)
    form = client.get("/page").forms["form-newsletter"]
    data = dict(form.submit_fields("save"), mail="wrong")
    url = form.action.split("?")[0]
    answer = client.post(f"{url}?__page__={quote(page)}", data, status=303)
    assert "X-Evil" not in answer.headers
    assert re.match(
        r"(http://localhost(:80)?)?/(?![/\\])", answer.headers["Location"])


def test_altered_id(store):
    client = create_client({"newsletter": Newsletter()}, store=store)
    form = client.get("/page").forms["form-newsletter"]
    data = dict(form.submit_fields("save"), __formid__="form-');alert('")
    answer = client.post(form.action, data)
    assert answer.status_int == 200 and "alert('" not in answer


def test_protected_form(store):
    class Private(Newsletter):
        def POST(self, request, *, context=None):
            raise HTTPError(403)

    client = create_client({"newsletter": Private()}, store=store)
    form = client.get("/page").forms["form-newsletter"]
    form.submit("save", status=403)


def test_mounted(store):
    client = create_client({"newsletter": Newsletter()}, store=store)
    client.extra_environ["SCRIPT_NAME"] = "/app"
    form = client.get("/page?q=1").forms["form-newsletter"]
    data = dict(form.submit_fields("save"), mail="wrong")
    answer = client.post(form.action, data, status=303)
    assert answer.headers["Location"].endswith("/app/page?q=1")
    assert "Invalid email" in client.get("/page?q=1")


class Tabs(ComposedPage):

    def render(self, request, sections, *, context=None):
        return "".join(section.content or "" for section in sections)


def create_tabs():
    tabs = Tabs(show_all=True)
    tabs.register(..., name="a")(Newsletter())
    tabs.register(..., name="b")(Newsletter())
    return tabs


def test_composed_page_in_a_slot(store):
    client = create_client({"tabs": create_tabs()}, store=store)
    page = submit(client.get("/page"), "tabs__b", mail="wrong").follow()
    assert page.request.path == "/page"
    assert page.forms["form-tabs__a"]["mail"].value == ""
    assert page.forms["form-tabs__b"]["mail"].value == "wrong"
    assert submit(page, "tabs__b", mail="me@example.com").status_int == 303


def test_slot_of_a_composed_page(store):
    """The page is composed: its own forms answer as usual."""
    client = create_client(
        {"newsletter": Newsletter()}, store=store,
        extra={"tabs": create_tabs()})
    page = submit(client.get("/tabs?page=b"), mail="wrong").follow()
    assert page.request.path_qs == "/tabs?page=b"
    assert page.forms["form-newsletter"]["mail"].value == "wrong"
    answer = submit(page, "b", mail="bad")
    assert answer.status_int == 200
    assert answer.forms["form-newsletter"]["mail"].value == ""
    # Filled from the page that displays the errors of the other one.
    assert "Required" in submit(answer, mail="").follow()


class TwoSteps(Wizard):
    steps = (
        Step("one", Newsletter().get_schema(None)),
        Step("two", Newsletter().get_schema(None)))

    def render(self, request, sections, *, context=None):
        return "".join(section.content or "" for section in sections)

    def conclude(self, request, values, *, context=None):
        return Response.redirect("/thanks")


def test_wizard_in_a_slot(store):
    client = create_client({"steps": TwoSteps()}, store=store)
    page = submit(
        client.get("/page"), "steps", "next", mail="wrong").follow()
    assert page.request.path == "/page" and "Invalid email" in page
    # A valid step leads to the next one, on the page of the wizard.
    page = submit(page, "steps", "next", mail="me@example.com").follow()
    assert page.request.path == "/steps"
    form = page.forms["deform"]
    form["mail"] = "wrong"
    answer = form.submit("save", status=200)
    assert "Invalid email" in answer
    form["mail"] = "me@example.com"
    assert form.submit("save").location.endswith("/thanks")


@pytest.mark.parametrize("resolver", (TrajectResolver, TraversingResolver))
def test_context(store, resolver):
    """The form and the page receive the object of their own address."""
    seen = []

    class OnContext(Newsletter):

        @trigger(name="save", title="Save")
        def save(self, request, data, *, context):
            seen.append(context)
            return super().save(request, data, context=context)

    client = create_client(
        {"newsletter": OnContext()}, store=store, resolver=resolver())
    client.app.services.register_value(PublicationRoot, PublicationRoot())
    page = submit(client.get("/page"), mail="wrong").follow()
    assert page.request.path == "/page" and "Invalid email" in page
    assert seen and seen[0] is not None
