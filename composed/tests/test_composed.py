import pytest
import wrapt
from chameleon_rs.zpt.template import PageTemplate
from html import escape
from html_resources.library import Library
from html_resources.store import Repository
from kettu.exceptions import HTTPError
from prejudice import ConstraintError, HTTPConstraintError
from structlog.testing import capture_logs
from webtest import TestApp
from wolfsgi.composed import ComposedPage
from wolfsgi.core.resolvers import APIView
from wolfsgi.core.resolvers.traject import TrajectResolver
from wolfsgi.wsgi import Application, Request, Response
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.embedded import Embedded
from wolfsgi.wsgi.rendering.html import BoundResources
from wolfsgi.wsgi.rendering.ui import UI
from wolfsgi.wsgi.resources import ResourceManager


class Tabs(ComposedPage):

    def render(self, request, sections, *, context=None):
        links = "".join(
            f'<a href="{escape(section.url)}">{escape(section.title)}</a>'
            for section in sections)
        return f"<nav>{links}</nav>" + "".join(
            f"<section>{section.content}</section>" for section in sections
            if section.content is not None)


both_modes = pytest.mark.parametrize("show_all", (False, True))


def create_ui():
    ui = UI()

    @ui.layouts.register(..., name="")
    def layout(request, *, view, context, name, content):
        return (f"<html><head></head><body><b>{type(view).__name__}</b>"
                f"{content}</body></html>")

    @ui.layouts.register(..., name="mail")
    def mail(request, *, view, context, name, content):
        return f"<mail>{content}</mail>"

    return ui


def compose(show_all=False, **views):
    page = Tabs(show_all=show_all)
    for name, view in views.items():
        page.register(..., name=name)(view)
    return page


def create_client(show_all=False, **views):
    app = Application()
    app.use(create_ui())
    app.resolver.router.register("/")(compose(show_all, **views))
    return TestApp(app)


@responds(formats.HTML)
@renderer
def first(request):
    return "[first]"


class Second(APIView):

    @responds(formats.HTML)
    @renderer
    def GET(self, request):
        return "[second]"

    @responds(formats.HTML)
    @renderer
    def POST(self, request):
        return "[posted]"


def test_one_view():
    client = create_client(first=first, second=Second)
    page = client.get("/")
    assert "[first]" in page and "[second]" not in page
    assert [a["href"] for a in page.html.find_all("a")] == [
        "?page=first", "?page=second"]
    page = client.get("/?page=second")
    assert "[second]" in page and "[first]" not in page
    # A single layout: the one of the composed page.
    assert page.text.count("<b>") == page.text.count("<b>Tabs</b>") == 1


def test_all_the_views():
    client = create_client(True, first=first, second=Second)
    page = client.get("/")
    assert "[first]" in page and "[second]" in page
    assert page.text.count("<b>") == 1
    # Only the opened one is displayed after a POST.
    page = client.post("/?page=second")
    assert "[posted]" in page and "?page=first" in page
    assert "[first]" not in page and "[second]" not in page


def test_sections():
    received = []

    class Recorder(ComposedPage):

        def render(self, request, sections, *, context=None):
            received.extend(sections)
            return ""

    page = Recorder(show_all=True)
    page.register(..., name="first")(first)
    page.register(
        ..., name="a&b", title="Last", order=2, icon="ph-key",
        description="The last one")(Second)
    page.register(..., name="refused", order=-1)(
        responds(formats.HTML)(refuse_with_an_error))
    app = Application()
    app.use(create_ui())
    app.resolver.router.register("/")(page)
    TestApp(app).get("/?page=first")
    assert [tuple(section) for section in received] == [
        ("refused", "refused", "?page=refused", False, None, "", ""),
        ("first", "first", "?page=first", True, "[first]", "", ""),
        ("a&b", "Last", "?page=a%26b", False, "[second]",
         "ph-key", "The last one"),
    ]


@both_modes
def test_render_with_a_template(show_all):
    template = PageTemplate("""<p tal:repeat="section sections">
        ${type(view).__name__} ${section.name} ${structure: section.content}
    </p>""")

    class Paragraphs(ComposedPage):

        # The layout of the page is not repeated here.
        @renderer(template=template)
        def render(self, request, sections, *, context=None):
            return {"sections": sections}

    outer, inner = Paragraphs(show_all=show_all), Paragraphs(selector="sub")
    outer.register(..., name="inner")(inner)
    inner.register(..., name="first")(first)
    page = create_routes(page=outer).get("/page")
    assert page.text.split("<p>")[1].split() == ["Paragraphs", "inner"]
    assert page.text.split("<p>")[2].split()[:3] == [
        "Paragraphs", "first", "[first]"]
    assert page.text.count("<b>") == page.text.count("<b>Paragraphs</b>") == 1


def test_render_is_abstract():
    with pytest.raises(TypeError, match="render"):
        ComposedPage()


@both_modes
def test_refused_requests(show_all):
    client = create_client(show_all, first=first, second=Second)
    client.get("/?page=unknown", status=404)
    client.post("/?page=unknown", status=404)
    client.post("/", status=400)
    # A function only displays something.
    client.post("/?page=first", status=405)


def test_nothing_to_display():
    create_client().get("/", status=404)
    create_client(True).get("/", status=200)


@both_modes
def test_a_response_is_left_untouched(show_all):
    @responds(formats.HTML)
    def moved(request):
        return Response.redirect("/elsewhere")

    client = create_client(show_all, first=first, moved=moved)
    assert client.get(
        "/?page=moved", status=303).location.endswith("/elsewhere")
    client.get("/", status=200)


def test_other_formats_are_refused():
    export = responds(formats.CSV)(lambda request: [["a"]])
    for view in (export, renderer(lambda request: "")):
        with pytest.raises(TypeError, match="needs @responds"):
            compose(export=view)


def test_resources(tmp_path):
    for name in ("option.js", "service.js"):
        (tmp_path / name).write_text("")
    library = Library.from_discovery("lib", tmp_path)
    repository = Repository()
    repository.add(library)

    @responds(formats.HTML, resources=[library.bind("option.js")])
    @renderer
    def with_option(request):
        return "one"

    @responds(formats.HTML)
    @renderer
    def with_service(request):
        request.get(BoundResources).add(library.bind("service.js"))
        return "two"

    views = {"option": with_option, "service": with_service}
    client = create_client(True, **views)
    client.app.use(ResourceManager(repository, "/static"))
    for url in ("/", "/?page=option", "/?page=service"):
        page = client.get(url).text
        assert page.count("option.js") == page.count("service.js") == 1

    client = create_client(**views)
    client.app.use(ResourceManager(repository, "/static"))
    assert "service.js" not in client.get("/?page=option")


def test_only_the_included_view_loses_its_layout():
    rendered = []

    @renderer(layout_name="mail")
    def mail(request):
        return "hello"

    @responds(formats.HTML)
    @renderer
    def sender(request):
        rendered.append(mail(request))
        return "sent"

    create_client(sender=sender).get("/")
    assert rendered == ["<mail>hello</mail>"]


def refuse_with_an_error(request):
    raise HTTPError(403)


def refuse_with_a_response(request):
    return Response.redirect("/login")


@both_modes
@pytest.mark.parametrize("refuse, status", (
    (refuse_with_an_error, 403), (refuse_with_a_response, 303)))
def test_a_decorator_under_responds(tmp_path, show_all, refuse, status):
    (tmp_path / "secret.js").write_text("")
    library = Library.from_discovery("lib", tmp_path)
    repository = Repository()
    repository.add(library)

    @wrapt.decorator
    def only_admin(wrapped, instance, args, kwargs):
        if "admin" not in args[0].query:
            return refuse(args[0])
        return wrapped(*args, **kwargs)

    class Secret(APIView):

        @responds(formats.HTML, resources=[library.bind("secret.js")])
        @only_admin
        @renderer
        def GET(self, request):
            return "[secret]"

    client = create_client(show_all, first=first, secret=Secret)
    client.app.use(ResourceManager(repository, "/static"))
    client.get("/?page=secret", status=status)
    page = client.get("/?page=secret&admin=1")
    assert "[secret]" in page and "secret.js" in page
    assert page.text.count("<b>") == page.text.count("<b>Tabs</b>") == 1

    # It is only a link when it is refused, without being opened.
    page = client.get("/", status=200)
    assert "[first]" in page and "?page=secret" in page
    assert "[secret]" not in page and "secret.js" not in page
    assert ("[secret]" in client.get("/?admin=1")) is show_all


def test_a_decorator_above_responds():
    @wrapt.decorator
    def only_admin(wrapped, instance, args, kwargs):
        raise HTTPError(403)

    class Secret(APIView):

        @only_admin
        @responds(formats.HTML)
        def POST(self, request):
            return "[secret]"

    # It would be skipped.
    for view in (Secret, only_admin(first)):
        with pytest.raises(TypeError, match="above its other decorators"):
            compose(secret=view)


def test_conditions():
    def never(request, *, view, context):
        raise ConstraintError("Never.")

    page = compose(True, first=first)
    page.register(..., name="hidden", conditions=(never,))(Second)
    app = Application()
    app.use(create_ui())
    app.resolver.router.register("/")(page)
    client = TestApp(app)
    assert "hidden" not in client.get("/")
    client.get("/?page=hidden", status=404)
    client.post("/?page=hidden", status=404)


@both_modes
def test_nested(show_all):
    inner = Tabs(selector="sub", show_all=show_all)
    client = create_client(show_all, inner=inner)
    # Once it is included: its URLs are those of its place.
    inner.register(..., name="first")(first)
    inner.register(..., name="second")(Second)
    page = client.post("/?page=inner&sub=second")
    assert "[posted]" in page
    assert page.html.find("a", href="?page=inner&sub=first")
    assert page.text.count("<b>") == page.text.count("<b>Tabs</b>") == 1


def create_routes(**pages):
    app = Application()
    app.use(create_ui())
    for path, page in pages.items():
        app.resolver.router.register(f"/{path}")(page)
    return TestApp(app)


def links(page):
    return [link["href"] for link in page.html("a")]


def test_three_levels():
    # From the outer one to the inner one, then the other way round.
    for order in (1, -1):
        outer, middle, inner = [
            Tabs(selector=name) for name in ("a", "b", "c")]
        for register in [
                lambda: outer.register(..., name="middle")(middle),
                lambda: middle.register(..., name="inner")(inner),
                lambda: inner.register(..., name="first")(first)][::order]:
            register()
        page = create_routes(page=outer).get("/page")
        assert "[first]" in page
        assert links(page) == [
            "?a=middle", "?a=middle&b=inner", "?a=middle&b=inner&c=first"]


def test_the_same_page_in_several_places():
    shared = Tabs(selector="sub")
    shared.register(..., name="first")(first)
    one, two = Tabs(), Tabs()
    one.register(..., name="x")(shared)
    two.register(..., name="y")(shared)
    client = create_routes(one=one, two=two, alone=shared)
    assert links(client.get("/one")) == ["?page=x", "?page=x&sub=first"]
    assert links(client.get("/two")) == ["?page=y", "?page=y&sub=first"]
    assert links(client.get("/alone")) == ["?sub=first"]


def test_embedded():
    """Each view has its own, even after the error of another one."""
    found = []

    @responds(formats.HTML)
    @renderer
    def show(request):
        found.append(request.get(Embedded))
        return ""

    @responds(formats.HTML)
    @renderer
    def fail(request):
        raise RuntimeError("Broken.")

    outer = Tabs(show_all=True)
    inner = Tabs(selector="sub", show_all=True)
    outer.register(..., name="inner")(inner)
    outer.register(..., name="last", order=1)(show)
    inner.register(..., name="fail")(fail)
    inner.register(..., name="show", order=1)(show)
    page = create_routes(page=outer).get("/page")
    assert found == [
        ("?page=inner&sub=show", "inner__show"), ("?page=last", "last")]
    assert links(page)[:2] == ["?page=inner", "?page=last"]


def nest(*selectors, **options):
    """Some pages, each one in the previous one."""
    outer = page = Tabs(selector=selectors[0], **options)
    for selector in selectors[1:]:
        inner = Tabs(selector=selector)
        page.register(..., name="inner", order=1)(inner)
        page = inner
    page.register(..., name="first")(first)
    return outer


@pytest.mark.parametrize("selectors", (
    ("page", "page"), ("page", "sub", "page"), ("page", "sub", "sub")))
def test_the_same_selector(selectors):
    client = create_routes(page=nest(*selectors))
    with capture_logs() as logs:
        client.get("/page", status=500)
    assert "needs another selector" in str(logs)


def test_a_page_in_itself():
    page = Tabs()
    page.register(..., name="again")(page)
    create_routes(page=page).get("/page", status=500)


def test_the_same_selector_of_a_view_that_is_not_opened():
    outer = nest("page", "page", show_all=True)
    outer.register(..., name="second")(Second)
    with capture_logs() as logs:
        page = create_routes(page=outer).get("/page?page=second")
    assert "[second]" in page and "[first]" not in page
    assert [log["log_level"] for log in logs if "failed" in log["event"]] == [
        "error"]


def create_toggle_client(**options):
    page = Tabs(**options)
    page.register(..., name="first")(first)
    page.register(..., name="second", order=1)(Second)
    return create_routes(**{"": page})


@pytest.mark.parametrize("options, url, displays_all", (
    ({"toggle": "all"}, "/", False),
    ({"toggle": "all"}, "/?all=1", True),
    ({"toggle": "all"}, "/?page=first&all=1", True),
    ({"toggle": "all"}, "/?all=true", True),
    ({"toggle": "all"}, "/?all=", True),
    ({"toggle": "all", "show_all": True}, "/", True),
    ({"toggle": "all", "show_all": True}, "/?all=0", False),
    ({"toggle": "all", "show_all": True}, "/?all=none", True),
    # Without a toggle, the URL doesn't matter.
    ({}, "/?all=1", False),
    ({}, "/?all=maybe", False),
    ({"show_all": True}, "/?all=0", True),
))
def test_toggle(options, url, displays_all):
    page = create_toggle_client(**options).get(url)
    assert "[first]" in page
    assert ("[second]" in page) is displays_all


@pytest.mark.parametrize("url, expected", (
    ("/", "?page=first"),
    ("/?all=1", "?page=first&all=1"),
    ("/?all=0", "?page=first&all=0"),
    ("/?all=Yes", "?page=first&all=1"),
    ("/?all=off", "?page=first&all=0"),
))
def test_links_keep_the_toggle(url, expected):
    page = create_toggle_client(toggle="all").get(url)
    assert page.html.a["href"] == expected


def test_malformed_toggle():
    create_toggle_client(toggle="all").get("/?all=maybe", status=400)


def test_toggle_and_conditions():
    def never(request, *, view, context):
        raise ConstraintError("Never.")

    page = Tabs(toggle="all")
    page.register(..., name="first")(first)
    page.register(..., name="hidden", conditions=(never,))(Second)
    app = Application()
    app.use(create_ui())
    app.resolver.router.register("/")(page)
    client = TestApp(app)
    page = client.get("/?all=1")
    assert "hidden" not in page and "[second]" not in page
    client.get("/?page=hidden&all=1", status=404)


def test_nested_toggles():
    outer = Tabs(toggle="all")
    inner = Tabs(selector="sub", toggle="subs")
    outer.register(..., name="inner")(inner)
    inner.register(..., name="first")(first)
    inner.register(..., name="second", order=1)(Second)
    app = Application()
    app.use(create_ui())
    app.resolver.router.register("/")(outer)
    client = TestApp(app)
    assert "[second]" not in client.get("/?all=1")
    page = client.get("/?all=1&subs=1")
    assert "[second]" in page
    assert page.html.find("a", href="?page=inner&all=1&sub=second&subs=1")


def test_nested_with_the_same_toggle():
    outer = Tabs(toggle="all")
    inner = Tabs(selector="sub", toggle="all")
    outer.register(..., name="inner")(inner)
    inner.register(..., name="first")(first)
    inner.register(..., name="second", order=1)(Second)
    app = Application()
    app.use(create_ui())
    app.resolver.router.register("/")(outer)
    client = TestApp(app)
    assert "[second]" not in client.get("/")
    assert "[second]" in client.get("/?all=1")


def test_context():
    class Folder:
        name = "docs"

    app = Application(resolver=TrajectResolver())
    app.use(create_ui())

    @app.resolver.contexts.register(Application, "/folder")
    def get_folder(request, application) -> Folder:
        return Folder()

    class Named(APIView):

        @responds(formats.HTML)
        @renderer
        def GET(self, request, *, context):
            return f"[{context.name}]"

    app.resolver.views.register(Folder, "/")(compose(named=Named))
    assert "[docs]" in TestApp(app).get("/folder")


def test_types():
    """The most specific one is displayed, whatever the order."""
    class Document:
        pass

    class Invoice(Document):
        pass

    class Special(Request):
        pass

    def show(text):
        return responds(formats.HTML)(lambda request, context=None: text)

    def get(context, request_cls=Request):
        app = Application(request_cls=request_cls)
        app.use(create_ui())
        app.resolver.router.register("/")(
            lambda request: page.GET(request, context=context))
        return TestApp(app).get("/?page=x")

    page = Tabs()
    page.register({"context": Invoice}, name="x")(show("[invoice]"))
    page.register(..., name="x")(show("[any]"))
    page.register({"context": Document}, name="x")(show("[document]"))
    page.register({"request": Special}, name="x")(show("[special]"))
    assert "[invoice]" in get(Invoice())
    assert "[document]" in get(Document())
    assert "[any]" in get(None)
    assert "[special]" in get(None, Special)

    with pytest.raises(ValueError):
        page.register({"context": Document}, name="x")(show(""))


@pytest.mark.parametrize("refusal", (
    HTTPError(403), HTTPConstraintError("Not yours.", 403)))
def test_errors(refusal):
    @responds(formats.HTML)
    def fails(request):
        raise ValueError("Broken.")

    @responds(formats.HTML)
    def refused(request):
        raise refusal

    client = create_client(True, first=first, fails=fails, refused=refused)
    with capture_logs() as logs:
        page = client.get("/")
    # Only links.
    assert "[first]" in page and page.text.count("<section>") == 1
    assert "?page=fails" in page and "?page=refused" in page
    # A refusal is not a failure.
    failure, = (log for log in logs if log["log_level"] == "error")
    assert failure["event"] == "/: the view 'fails' failed."
    assert failure["exc_info"] is True

    client.get("/?page=fails", status=500)
    client.get("/?page=refused", status=403)


def test_method_not_allowed():
    client = create_client(first=first)
    answer = client.post("/?page=first", status=405)
    assert answer.headers["Allow"] == "GET"


class Item(APIView):

    @responds(formats.HTML)
    def GET(self, request):
        return "[item]"

    # Their answers are not put in a page: any format is accepted.
    @responds(formats.JSON)
    def PUT(self, request):
        return {"method": request.method}

    def PATCH(self, request):
        return Response.redirect("/elsewhere")

    def DELETE(self, request):
        return Response(204)


@both_modes
def test_other_methods(show_all):
    client = create_client(show_all, first=first, item=Item)
    # The answer of the view, as it is.
    assert client.put("/?page=item").json == {"method": "PUT"}
    client.patch("/?page=item", status=303)
    assert client.delete("/?page=item", status=204).body == b""

    # Never the first one by default.
    for call in (client.put, client.patch, client.delete):
        call("/", status=400)
        call("/?page=unknown", status=404)
        assert call("/?page=first", status=405).headers["Allow"] == "GET"
    allowed = client.post("/?page=item", status=405).headers["Allow"]
    assert set(allowed.split(", ")) == {"GET", "PUT", "PATCH", "DELETE"}


@both_modes
def test_other_methods_in_a_nested_page(show_all):
    outer, inner = Tabs(show_all=show_all), Tabs(
        selector="sub", show_all=show_all)
    outer.register(..., name="inner")(inner)
    inner.register(..., name="first")(first)
    inner.register(..., name="item", order=1)(Item)
    client = create_routes(page=outer)
    answer = client.put("/page?page=inner&sub=item")
    assert answer.json == {"method": "PUT"}
    client.delete("/page?page=inner&sub=item", status=204)
    client.delete("/page?page=inner&sub=first", status=405)
    client.delete("/page?page=inner", status=400)
    client.delete("/page?sub=item", status=400)


@both_modes
def test_other_methods_with_conditions(show_all):
    def is_admin(request, *, view, context):
        if "admin" not in request.query:
            raise ConstraintError("Not an admin.")

    page = Tabs(show_all=show_all)
    page.register(..., name="item", conditions=(is_admin,))(Item)
    client = create_routes(page=page)
    client.delete("/page?page=item", status=404)
    client.delete("/page?page=item&admin=1", status=204)


def test_a_decorator_on_another_method():
    @wrapt.decorator
    def only_admin(wrapped, instance, args, kwargs):
        raise HTTPError(403)

    class Protected(APIView):

        @only_admin
        @responds(formats.JSON)
        def DELETE(self, request):
            return {}

    # Contrary to a GET, nothing is skipped.
    create_client(item=Protected).delete("/?page=item", status=403)


def test_head_and_options():
    client = create_client(first=first, item=Item)
    assert client.head("/?page=item", status=200).body == b""
    allowed = client.options("/?page=item", status=405).headers["Allow"]
    assert set(allowed.split(", ")) == {
        "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"}
