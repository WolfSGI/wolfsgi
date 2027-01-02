"""The views that only live in a slot: `/page/@@slot:name`."""
import re
from contextlib import contextmanager
from copy import deepcopy
import pytest
from chameleon_rs.zpt.template import PageTemplate
from html_resources.library import Library
from html_resources.store import Repository
from http_session import Session, Store
from kettu.exceptions import HTTPError
from prejudice.errors import ConstraintError
from webtest import TestApp
from wolfsgi.core.container import Phase, closing
from wolfsgi.core.resolvers import APIView
from wolfsgi.core.resolvers.traject import TrajectResolver
from wolfsgi.core.resolvers.traversing import TraversingResolver
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.middlewares import HTTPSession, NoAnonymous
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.embedded import Embedded, embed, show_view
from wolfsgi.wsgi.rendering.slot_views import page_url
from wolfsgi.wsgi.rendering.templates import EXPRESSION_TYPES
from wolfsgi.wsgi.rendering.ui import UI
from wolfsgi.wsgi.resources import ResourceManager


LAYOUT = PageTemplate(
    "<html><head></head><body>${structure: content}"
    "<aside>${structure: slot:mail}</aside><nav>${structure: slot:left}</nav>"
    "<div>${structure: slot:the été/side}</div></body></html>",
    expression_types={**PageTemplate.expression_types, **EXPRESSION_TYPES})


class Mail(APIView):
    """What a form does, without one."""

    @responds(formats.HTML)
    @renderer
    def GET(self, request):
        embedded = request.get(Embedded)
        return f'<form id="{embedded.id}" action="{embedded.url}"></form>'

    @responds(formats.HTML)
    @renderer
    def POST(self, request):
        assert request.method == "POST"
        match dict(request.data.form or ()).get("mail"):
            case "fail":
                raise RuntimeError("Broken.")
            case "refuse":
                raise HTTPError(403)
            case "":
                return f"Required at {request.get(Embedded).url}"
        return Response.redirect("/thanks")

    def PUT(self, request):
        return Response.json({"method": request.method})


@responds(formats.HTML)
@renderer
def show_page(request, context=None):
    assert request.method in ("GET", "HEAD")
    return f"<h1>{request.path} {request.query.get('q')}</h1>"


@pytest.fixture
def ui():
    ui = UI()

    @ui.layouts.register(..., name="")
    @renderer(template=LAYOUT, layout_name=None)
    def layout(request, *, view, context, name, content):
        return {"content": content}

    return ui


@pytest.fixture
def mail_slot(ui):
    @ui.slots.register(..., name="mail")
    def mail_slot(request, *, view, context, items):
        return show_view(request, Mail())


class Left:

    def __call__(self, request, *, view, context, items):
        return "".join(
            item(request, manager=self, view=view, context=context)
            for item in items)


def create_app(ui, page=show_page, middlewares=()):
    app = Application(middlewares=middlewares)
    app.use(ui)
    app.resolver.router.register("/page")(page)
    return app


def get_actions(page):
    return re.findall(r'action="([^"]*)"', page.text)


def test_display(ui, mail_slot):
    page = TestApp(create_app(ui)).get("/page")
    assert '<form id="slot-mail" action="/page/@@slot:mail">' in page


def test_answers(ui, mail_slot):
    client = TestApp(create_app(ui))
    client.post("/page", {"mail": "me"}, status=405)

    answer = client.post("/page/@@slot:mail", {"mail": "me"}, status=303)
    assert answer.headers["Location"] == "/thanks"

    # The page is around.
    answer = client.post("/page/@@slot:mail?q=1", {"mail": ""}, status=200)
    assert "<h1>/page 1</h1>" in answer
    assert "<aside>Required at /page/@@slot:mail?q=1</aside>" in answer

    client.post("/page/@@slot:mail", {"mail": "refuse"}, status=403)
    client.post("/page/@@slot:mail", {"mail": "fail"}, status=500)


@pytest.mark.parametrize("method", ("get", "head"))
def test_reload(ui, mail_slot, method):
    """After an error, the browser is at this address."""
    answer = getattr(TestApp(create_app(ui)), method)("/page/@@slot:mail?q=1")
    if method == "get":
        assert "<h1>/page 1</h1>" in answer
        assert get_actions(answer) == ["/page/@@slot:mail?q=1"]


def test_other_methods(ui, mail_slot):
    """Answered by the view: the page is never called with them."""
    client = TestApp(create_app(ui))
    assert client.put("/page/@@slot:mail").json == {"method": "PUT"}
    refused = client.delete("/page/@@slot:mail", status=405)
    assert refused.headers["Allow"] == "GET, POST, PUT"


@pytest.mark.parametrize("path", (
    "/page/@@slot:other", "/page/@@slot:", "/page/@@slot:mail/item",
    "/other/@@slot:mail", "/page/@@slot:mail/@@slot:mail"))
def test_unknown(ui, mail_slot, path):
    TestApp(create_app(ui)).post(path, {"mail": "me"}, status=404)


def test_hidden_slot(ui):
    def refuse(*args, **kwargs):
        raise ConstraintError("No.")

    @ui.slots.register(..., name="mail", conditions=(refuse,))
    def mail_slot(request, *, view, context, items):
        raise AssertionError("Never called.")

    client = TestApp(create_app(ui))
    client.post("/page/@@slot:mail", {"mail": "me"}, status=404)


def test_page_that_answers(ui, mail_slot):
    """It tells why there is no slot."""
    def login(request):
        return Response.redirect("/login")

    client = TestApp(create_app(ui, page=login))
    answer = client.post("/page/@@slot:mail", {"mail": "me"}, status=303)
    assert answer.headers["Location"] == "/login"


def test_malformed_name(ui, mail_slot):
    client = TestApp(create_app(ui))
    client.post("/page/@@slot:%ff", {"mail": "me"}, status=400)


def test_items(ui):
    def refuse(*args, **kwargs):
        raise ConstraintError("No.")

    def item(request, manager, view, context):
        return show_view(request, Mail())

    for name in ("left", "the été/side"):
        ui.slots.register(..., name=name)(Left)
    ui.subslots.register({"manager": Left}, name="search")(item)
    ui.subslots.register({"manager": Left}, name="mail & co")(item)
    ui.subslots.register(
        {"manager": Left}, name="secret", conditions=(refuse,))(item)

    client = TestApp(create_app(ui))
    page = client.get("/page")
    actions = get_actions(page)
    assert actions == [
        "/page/@@slot:left/search", "/page/@@slot:left/mail%20%26%20co",
        "/page/@@slot:the%20%C3%A9t%C3%A9/side/search",
        "/page/@@slot:the%20%C3%A9t%C3%A9/side/mail%20%26%20co"]
    ids = re.findall(r'id="([^"]+)"', page.text)
    assert ids[0] == "slot-left__search"
    assert len(set(ids)) == 4

    for action in actions:
        answer = client.post(action, {"mail": ""})
        # Only this one.
        assert answer.text.count("Required") == 1
        assert f"Required at {action}" in answer
        client.post(action, {"mail": "me"}, status=303)

    for name in ("left/secret", "left/none", "left", "search"):
        client.post(f"/page/@@slot:{name}", {"mail": "me"}, status=404)


def test_slot_in_an_item(ui, mail_slot):
    """Each one has its own address, even after the other."""
    inner = PageTemplate(
        "${structure: slot:mail}", expression_types=LAYOUT.expression_types)
    ui.slots.register(..., name="left")(Left)

    @ui.subslots.register({"manager": Left}, name="both")
    @renderer(template=inner, layout_name=None)
    def both(request, manager, view, context):
        return {}

    @ui.subslots.register({"manager": Left}, name="after")
    def after(request, manager, view, context):
        return show_view(request, Mail())

    page = TestApp(create_app(ui)).get("/page")
    assert get_actions(page) == [
        "/page/@@slot:mail", "/page/@@slot:mail", "/page/@@slot:left/after"]


def test_called_once(ui, mail_slot):
    """Even if the page has the same slot twice."""
    called = []

    class Counted(Mail):

        @responds(formats.HTML)
        @renderer
        def POST(self, request):
            called.append(request.method)
            return "Done."

    both = PageTemplate(
        "<p>${structure: slot:twice}</p><p>${structure: slot:twice}</p>",
        expression_types=LAYOUT.expression_types)

    @ui.slots.register(..., name="twice")
    def twice(request, *, view, context, items):
        return show_view(request, Counted())

    @responds(formats.HTML)
    @renderer(template=both)
    def page(request):
        return {}

    client = TestApp(create_app(ui, page=page))
    answer = client.post("/page/@@slot:twice")
    assert called == ["POST"]
    assert answer.text.count("Done.") == 1


@pytest.mark.parametrize("path, mounted, expected", (
    ("/", "", "/@@slot:mail"),
    ("/", "/app", "/app/@@slot:mail"),
    ("/page", "/app", "/app/page/@@slot:mail"),
    ("/page/", "", "/page/@@slot:mail"),
    ("//page", "", "/page/@@slot:mail"),
    ("/caf%C3%A9 1", "", "/caf%C3%A9%201/@@slot:mail"),
))
def test_address(ui, mail_slot, path, mounted, expected):
    app = create_app(ui)
    app.resolver.router.register("/")(show_page)
    app.resolver.router.register("/café 1")(show_page)
    client = TestApp(app, extra_environ={"SCRIPT_NAME": mounted})
    environ = {"PATH_INFO": path.replace("%C3%A9", "\xc3\xa9")}
    page = client.get("/", extra_environ=environ)
    assert get_actions(page) == [expected]
    sent = client.post(
        expected.removeprefix(mounted), {"mail": "me"}, status=303)
    assert sent.headers["Location"] == "/thanks"


def test_query_is_quoted(ui, mail_slot):
    """A view can write its URL in the page as it is."""
    client = TestApp(create_app(ui))
    page = client.get("/page?q='\"<b>")
    assert get_actions(page) == ["/page/@@slot:mail?q=%27%22%3Cb%3E"]


@pytest.mark.parametrize("resolver", (TrajectResolver, TraversingResolver))
def test_other_resolvers(ui, mail_slot, resolver):
    app = Application(resolver=resolver())
    app.use(ui)
    if resolver is TraversingResolver:
        from wolfsgi.core.resolvers.traversing import PublicationRoot
        app.services.register_value(PublicationRoot, PublicationRoot())
    app.resolver.views.register(object, "/page")(show_page)
    client = TestApp(app)
    assert get_actions(client.get("/page")) == ["/page/@@slot:mail"]
    client.post("/page/@@slot:mail", {"mail": "me"}, status=303)
    assert "Required" in client.post("/page/@@slot:mail", {"mail": ""})


# What is around the page.

def test_middlewares(ui, mail_slot):
    """They see what was sent, before and after, and receive the answer."""
    seen = []

    def spy(handler):
        def middleware(request):
            seen.append((request.method, request.path))
            response = handler(request)
            seen.append((request.method, request.path, response.status))
            return response
        return middleware

    app = create_app(ui, middlewares=(spy,))
    TestApp(app).post("/page/@@slot:mail", {"mail": "me"})
    assert seen == [
        ("POST", "/page/@@slot:mail"), ("POST", "/page/@@slot:mail", 303)]


def test_installation(ui, mail_slot):
    """Whenever the UI is installed, and whatever comes after it."""
    seen = []

    def spy(handler):
        def middleware(request):
            response = handler(request)
            seen.append((request.method, response.status))
            return response
        return middleware

    given = [spy]
    app = Application(middlewares=given)
    client = TestApp(app)
    client.get("/", status=404)

    app.use(ui)
    app.resolver.router.register("/page")(show_page)
    client.post("/page/@@slot:mail", {"mail": "me"}, status=303)
    assert seen == [("POST", 303)]
    assert given == [spy]

    other = Application()
    other.use(ui, UI())
    assert len(other.last_middlewares) == 1
    other.middlewares += (spy,)
    other.use(ui)
    other.resolver.router.register("/page")(show_page)
    TestApp(other).post("/page/@@slot:mail", {"mail": "me"}, status=303)
    assert seen == [("POST", 303)] * 2


def test_protected_page(ui, mail_slot):
    client = TestApp(create_app(ui, middlewares=(
        NoAnonymous(allowed_urls={"/other"}),)))
    client.post("/page/@@slot:mail", {"mail": "me"}, status=401)


def test_http_session_is_saved_before_a_redirection(ui):
    class MemoryStore(Store):
        TTL = 300
        data = {}

        def get(self, sid):
            return deepcopy(self.data.get(sid, {}))

        def set(self, sid, session):
            self.data[sid] = deepcopy(dict(session))

        def clear(self, sid):
            self.data[sid] = {}

        def delete(self, sid):
            self.data.pop(sid, None)

    class Remember(Mail):

        @responds(formats.HTML)
        @renderer
        def POST(self, request):
            request.get(Session)["mail"] = "me"
            return Response.redirect("/page")

    @ui.slots.register(..., name="mail")
    def mail_slot(request, *, view, context, items):
        return show_view(request, Remember())

    session = HTTPSession(
        store=MemoryStore(), secret="secret", salt="salt", secure=False)
    client = TestApp(create_app(ui, middlewares=(session,)))
    answer = client.post("/page/@@slot:mail", status=303)
    assert "Set-Cookie" in answer.headers
    assert list(MemoryStore.data.values()) == [{"mail": "me"}]


@pytest.mark.parametrize("mail, status, committed", (
    ("me", 303, [True]), ("fail", 500, []), ("refuse", 403, [])))
def test_page_that_hides_the_errors(ui, mail_slot, mail, status, committed):
    """The answer of the slot is not one of the failures of the page."""
    saved = []

    class Database:
        pass

    @closing(Phase.COMMIT)
    @contextmanager
    def connect():
        yield Database()
        saved.append(True)

    template = PageTemplate(
        "${structure: slot:mail}", expression_types=LAYOUT.expression_types)

    @renderer(template=template, layout_name=None)
    def part(request):
        return {}

    @responds(formats.HTML)
    @renderer
    def page(request):
        request.get(Database)
        try:
            return part(request)
        except Exception:
            return "Without it."

    app = create_app(ui, page=page)
    app.services.register_factory(
        Database, connect, suppress_context_exit=False)
    TestApp(app).post("/page/@@slot:mail", {"mail": mail}, status=status)
    assert saved == committed


def test_error_handler(ui):
    """It receives the error itself, and the request as it was sent."""
    class Broken(Exception):
        pass

    class Breaking(Mail):

        @responds(formats.HTML)
        @renderer
        def POST(self, request):
            raise Broken()

    @ui.slots.register(..., name="mail")
    def mail_slot(request, *, view, context, items):
        return show_view(request, Breaking())

    app = create_app(ui)

    @app.errors.register(Broken)
    def broken(request, error):
        return Response.error(409, f"{request.method} {request.path}")

    answer = TestApp(app).post("/page/@@slot:mail", status=409)
    assert answer.text == "POST /page/@@slot:mail"


def test_resources(ui, tmp_path):
    (tmp_path / "mail.js").write_text("")
    library = Library.from_discovery("shop", tmp_path)
    script = library.bind("mail.js")

    class Styled(Mail):

        @responds(formats.HTML, resources=[script])
        @renderer
        def GET(self, request):
            return "<form></form>"

    @ui.slots.register(..., name="mail")
    def mail_slot(request, *, view, context, items):
        return show_view(request, Styled())

    repository = Repository()
    repository.add(library)
    app = create_app(ui)
    app.use(ResourceManager(repository, "/static"))
    assert "/static/shop/mail.js" in TestApp(app).get("/page")


def test_slot_in_an_embedded_view(ui, mail_slot):
    """The ids are in those of the view, and the address is that of the page."""
    inner = PageTemplate(
        "${structure: slot:mail}", expression_types=LAYOUT.expression_types)

    @renderer(template=inner, layout_name=None)
    def part(request):
        return {}

    @responds(formats.HTML)
    def page(request):
        with embed(request, "?page=bank", "bank"):
            return part(request)

    assert '<form id="bank__slot-mail" action="/page/@@slot:mail">' in (
        TestApp(create_app(ui, page=page)).get("/page"))


def test_page_url(ui, mail_slot):
    @responds(formats.HTML)
    def page(request):
        return f"{page_url(request)} {page_url(request, include_query=True)}"

    client = TestApp(create_app(ui, page=page))
    assert client.get("/page?q=1").text == " "
    assert client.get("/page/@@slot:mail?q=1").text == "/page /page?q=1"
    assert client.get("/page/@@slot:mail").text == "/page /page"
