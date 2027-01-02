"""The URLs of the files, when they are served by a real application."""
import pytest
from chameleon_rs.zpt.template import PageTemplate
from html_resources.library import Library
from html_resources.resources import (
    CSSResource, InlineJSResource, JSResource)
from html_resources.store import Repository
from structlog.testing import capture_logs
from webtest import TestApp
from wolfsgi.wsgi import Application, Mapping
from wolfsgi.wsgi.rendering import formats, renderer, responds
from wolfsgi.wsgi.rendering.needed import BoundResources
from wolfsgi.wsgi.rendering.ui import UI
from wolfsgi.wsgi.resources import ResourceManager


PAGE = "<html><head></head><body></body></html>"
IMAGE = PageTemplate(
    """<img src="${ui.resource_url(request, path)}" />""")


@pytest.fixture
def library(tmp_path):
    def create(name, *files):
        folder = tmp_path / name
        folder.mkdir()
        for file in files:
            (folder / file).write_text("/* some code */")
        return Library.from_discovery(name, folder)
    return create


def manager(path, *libraries):
    repository = Repository()
    for library in libraries:
        repository.add(library)
    return ResourceManager(repository, path)


def create_app(*components, resources=()):
    """Its page needs these resources. `/image` shows `?path=`."""
    app = Application()
    app.use(UI(), *components)

    @app.resolver.router.register("/")
    @responds(formats.HTML, resources=resources)
    def page(request):
        return PAGE

    @app.resolver.router.register("/image")
    @responds(formats.HTML)
    @renderer(template=IMAGE, layout_name=None)
    def image(request):
        return {"path": request.query.get("path")}

    return app


def get_urls(page):
    """Those of the tags, in their order."""
    return [
        tag.get("src") or tag.get("href")
        for tag in page.html.select("script, link")]


def test_second_manager(library):
    one = library("one", "one.js")
    two = library("two", "two.css")
    with capture_logs() as logs:
        app = create_app(
            manager("/static", one), manager("/assets", two),
            resources=[one.bind("one.js"), two.bind("two.css")])
    warning, = [log for log in logs if log["log_level"] == "warning"]
    assert warning["event"].startswith(
        "A ResourceManager is already installed")
    assert warning["path"] == "/assets"

    # Both serve their files, but the pages only know the last one.
    client = TestApp(app)
    assert get_urls(client.get("/")) == ["http://localhost/assets/two/two.css"]
    client.get("/static/one/one.js", status=200)
    client.get("/assets/two/two.css", status=200)


def test_one_manager_for_each_application(library):
    """An application under another one has its own."""
    one = library("one", "one.js")
    two = library("two", "two.js")
    with capture_logs() as logs:
        site = create_app(
            manager("/static", one), resources=[one.bind("one.js")])
        site.sinks["/blog"] = create_app(
            manager("/static", two), resources=[two.bind("two.js")])
    assert not [log for log in logs if log["log_level"] == "warning"]

    client = TestApp(site)
    for page, url in (
            ("/", "http://localhost/static/one/one.js"),
            ("/blog/", "http://localhost/blog/static/two/two.js")):
        assert get_urls(client.get(page)) == [url]
        client.get(url, status=200)


def test_manager_at_the_root(library):
    # It is the only one that answers: this only looks at the URL.
    app = create_app(manager("/", library("shop", "shop.js")))
    with app.request_cls({
            "SERVER_NAME": "localhost", "SERVER_PORT": "80"}).bind(
                app.services) as request:
        url = request.get(UI).resource_url(request, "shop/shop.js")
    assert url == "http://localhost/shop/shop.js"


def test_missing_library(library):
    shop = library("shop", "shop.js")
    forgotten = library("forgotten", "chart.js")
    client = TestApp(create_app(manager("/static", shop), resources=[
        forgotten.bind("chart.js"), shop.bind("shop.js")]))

    with capture_logs() as logs:
        urls = [get_urls(client.get("/")) for _ in range(3)]
    assert urls == [["http://localhost/static/shop/shop.js"]] * 3
    # Only once, and not for each page.
    warning, = [log for log in logs if log["log_level"] == "warning"]
    assert warning["path"] == "forgotten/chart.js"


def test_resources_served_elsewhere(library):
    client = TestApp(create_app(manager("/static"), resources=[
        JSResource("lib.js", root="https://cdn.example.com"),
        CSSResource("shop/style.css", root="/front"),
    ]))
    with capture_logs() as logs:
        assert get_urls(client.get("/")) == [
            "https://cdn.example.com/lib.js", "/front/shop/style.css"]
    assert not [log for log in logs if log["log_level"] == "warning"]


def test_path_written_by_hand(library):
    """It is that of the repository, as it is."""
    client = TestApp(create_app(
        manager("/static", library("shop", "shop.js")),
        resources=[JSResource(path) for path in (
            "shop/shop.js", "/shop/shop.js", "shop/shop.js?v=2")]))
    with capture_logs() as logs:
        urls = get_urls(client.get("/"))
    assert urls == ["http://localhost/static/shop/shop.js"]
    assert [log["path"] for log in logs if log["log_level"] == "warning"] == [
        "/shop/shop.js", "shop/shop.js?v=2"]
    client.get("/image?path=shop/shop.js", status=200)
    client.get("/image?path=/shop/shop.js", status=500)


def test_mounted_application(library):
    shop = library("shop", "shop.js", "logo.svg")
    app = create_app(
        manager("/static", shop), resources=[shop.bind("shop.js")])
    # The same one, under several paths and for several hosts.
    client = TestApp(Mapping({"/app": app, "/other": app}))

    for path in ("/app", "/other"):
        for host in ("localhost", "example.com"):
            base = f"http://{host}{path}/static/shop"
            page = client.get(f"{path}/", headers={"Host": host})
            assert get_urls(page) == [f"{base}/shop.js"]
            page = client.get(
                f"{path}/image?path=shop/logo.svg", headers={"Host": host})
            assert page.html.img["src"] == f"{base}/logo.svg"
        client.get(f"{path}/static/shop/logo.svg", status=200)


@pytest.mark.parametrize("name, url", (
    ("logo.svg", "logo.svg"),
    ("my logo.svg", "my%20logo.svg"),
    ("été.svg", "%C3%A9t%C3%A9.svg"),
    ("a?b#c.svg", "a%3Fb%23c.svg"),
))
def test_url_of_an_image(library, name, url):
    client = TestApp(create_app(
        manager("/static", library("my:images", name))))
    page = client.get("/image", params={"path": f"my:images/{name}"})
    src = page.html.img["src"]
    assert src == f"http://localhost/static/my:images/{url}"
    client.get(src, status=200)


def test_url_of_an_unknown_image(library):
    app = create_app(manager("/static", library("shop", "logo.svg")))
    errors = []
    app.events.lifecycle.on_error.connect(
        lambda app, exc_info: errors.append(exc_info[1]), weak=False)
    TestApp(app).get("/image?path=shop/unknown.svg", status=500)
    error, = errors
    assert isinstance(error, LookupError)
    assert "The ResourceManager doesn't have 'shop/unknown.svg'." in str(error)


def test_tags_are_kept(library):
    shop = library("shop", "shop.js")
    resources = manager("/static", shop)
    client = TestApp(create_app(resources, resources=[shop.bind("shop.js")]))
    assert client.get("/").text == client.get("/").text
    kept = resources.get_tags.cache_info()
    assert (kept.hits, kept.misses) == (1, 1)

    # The host is chosen by the client: the memory has a limit.
    for number in range(300):
        client.get("/", headers={"Host": f"host{number}"})
    assert resources.get_tags.cache_info().currsize == 256


def test_manager_shared_by_two_applications(library):
    """The tags that it keeps are not mixed up."""
    shop = library("shop", "one.js", "two.js")
    shared = manager("/static", shop)
    client = TestApp(Mapping({
        f"/{name}": create_app(shared, resources=[shop.bind(f"{name}.js")])
        for name in ("one", "two")}))
    for name in ("one", "two", "one", "two"):
        url, = get_urls(client.get(f"/{name}/"))
        assert url == f"http://localhost/{name}/static/shop/{name}.js"
        client.get(url, status=200)


def test_inline_code_is_not_kept():
    resources = manager("/static")
    app = create_app(resources)

    @app.resolver.router.register("/hello")
    @responds(formats.HTML)
    def hello(request):
        name = request.query.get("name")
        request.get(BoundResources).add(InlineJSResource(f"hello('{name}')"))
        return PAGE

    client = TestApp(app)
    for name in ("Ana", "Bob"):
        client.get(f"/hello?name={name}").mustcontain(f"hello('{name}')")
    assert resources.get_tags.cache_info().currsize == 0
