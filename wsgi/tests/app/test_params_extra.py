import gc
import weakref
import pytest
from wolfsgi.core.decorators import ondemand
from wolfsgi.core.resolvers import Extra, Params
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.core.resolvers.traject import TrajectResolver
from wolfsgi.wsgi import Application, Request, Response


class Item:
    pass


class Named:
    """A service that asks for the variables of the path."""

    def __init__(self, svcs_container):
        self.name = svcs_container.get(Params)["name"]


class Equals:
    def __init__(self, value):
        self.value = value

    def matches(self, value):
        return value == self.value


class IsRequest:
    def matches(self, value):
        return isinstance(value, Request)


REQUIREMENTS = {"kind": Equals("a"), "request": IsRequest()}


def add_kind(handler):
    def middleware(request):
        request.get(Extra)["kind"] = "a"
        return handler(request)
    return middleware


def routes(view):
    resolver = RouteResolver()
    resolver.router.register(
        "/item/{name}", requirements=REQUIREMENTS)(view)
    return resolver


def traject(view):
    def factory(request, root) -> Item:
        return Item()

    def with_context(request, *, context):
        return view(request)

    resolver = TrajectResolver()
    resolver.contexts.register(Application, "/item")(factory)
    resolver.views.register(
        Item, "/{name}", requirements=REQUIREMENTS)(with_context)
    return resolver


@pytest.fixture(params=(routes, traject))
def create_app(request):
    def create(view):
        app = Application(resolver=request.param(view), middlewares=(add_kind,))
        app.services.register_factory(Named, Named)
        return app
    return create


def call(app):
    environ = {"REQUEST_METHOD": "GET", "PATH_INFO": "/item/zorro"}
    return b"".join(app(environ, lambda *args: None))


def test_ondemand(create_app):
    @ondemand
    def view(request: Request, params: Params, extra: Extra, named: Named):
        assert params is request.params is request.get(Params)
        assert extra is request.extra is request.get(Extra)
        assert extra == {"kind": "a"}
        assert named.name == "zorro"
        return Response(200, params["name"])

    assert call(create_app(view)) == b"zorro"


def test_no_service_without_a_demand(create_app):
    def view(request):
        # `Extra` was asked for by the middleware.
        assert Params not in request.services
        return Response(200, request.params["name"])

    assert call(create_app(view)) == b"zorro"


def test_params_once_the_services_are_closed(create_app):
    def view(request):
        raise LookupError

    app = create_app(view)
    app.errors.register(LookupError)(
        lambda request, error: Response(404, request.params["name"]))
    assert call(app) == b"zorro"


def test_request_is_freed_at_once(create_app):
    """Without waiting for the garbage collector."""
    seen = []

    def view(request):
        seen.append(weakref.ref(request))
        return Response(200)

    app = create_app(view)
    gc.collect()
    gc.disable()
    try:
        call(app)
        assert seen[0]() is None
    finally:
        gc.enable()


class OwnParams(Params):
    @property
    def initial(self):
        return self["name"][0]


def own_params(svcs_container):
    request = svcs_container.get(Request)
    request.params = OwnParams(request.params)
    return request.params


@pytest.mark.parametrize("early", (False, True))
def test_own_factory(create_app, early):
    """The resolver fills what the factory gave, even if it came before."""
    @ondemand
    def view(request: Request, params: Params, named: Named):
        assert params is request.params
        assert named.name == "zorro"
        return Response(200, params.initial)

    def ask_early(handler):
        def middleware(request):
            if early:
                assert request.get(Params) == {}
            return handler(request)
        return middleware

    app = create_app(view)
    app.middlewares += (ask_early,)
    app.services.register_factory(Params, own_params)
    assert call(app) == b"z"
