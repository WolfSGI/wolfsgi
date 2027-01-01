import pytest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
from autorouting import MatchedRoute
from kettu.datastructures import Data
from kettu.headers import Cookies, Query
from svcs import Container, Registry
from svcs.exceptions import ServiceNotFoundError
from wolfsgi.core.request import register_request_services
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.wsgi import Application, Request, Response


def create_environ(name):
    """An environ whose every part has this name."""
    body = f"name={name}".encode()
    return {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": f"/{name}",
        "QUERY_STRING": f"name={name}",
        "HTTP_COOKIE": f"name={name}",
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": BytesIO(body),
    }


def test_request_services_are_not_shared():
    """The factories are registered once, but not what they return."""
    together = Barrier(8)
    app = Application(resolver=RouteResolver())

    @app.resolver.router.register("/{name}", methods=["POST"])
    def view(request):
        # All the requests are in progress at the same time.
        together.wait(timeout=10)
        return Response(200, body=" ".join((
            request.get(Query)["name"][0],
            str(request.get(Cookies)["name"]),
            request.get(Data).form[0][1],
            request.get(MatchedRoute).params["name"],
        )))

    def call(number):
        name = f"n{number}"
        result = app(create_environ(name), lambda *args: None)
        return name, b"".join(result).decode()

    with ThreadPoolExecutor(8) as pool:
        for name, body in pool.map(call, range(80)):
            assert body == f"{name} {name} {name} {name}"


def test_request_services_values():
    registry = Registry()
    register_request_services(registry, Request)
    first = Request(create_environ("first"))
    second = Request(create_environ("second"))
    with first.bind(registry), second.bind(registry):
        for request in (first, second):
            assert request.get(Request) is request
            assert request.get(Query) is request.query
            assert request.get(Data) is request.data
        assert first.get(Query) is not second.get(Query)


def test_request_services_of_the_application():
    # Those of the developer are kept, registered before the application is
    # created or after.
    query = Query({"name": ("mine",)})
    before = Registry()
    before.register_value(Query, query)
    after = Registry()
    Application(resolver=RouteResolver(), services=before)
    Application(resolver=RouteResolver(), services=after)
    after.register_value(Query, query)
    for registry in (before, after):
        request = Request(create_environ("other"))
        with request.bind(registry):
            assert request.get(Query) is query
            assert request.get(Data) is request.data
            assert request.get(Request) is request


def test_request_services_route_not_resolved_yet():
    registry = Registry()
    register_request_services(registry, Request)
    request = Request(create_environ("name"))
    with request.bind(registry):
        assert request.get(MatchedRoute, default=None) is None
        with pytest.raises(ServiceNotFoundError):
            request.get(MatchedRoute)

        # This was not remembered.
        request.route = MatchedRoute("/name", "POST", None, {})
        assert request.get(MatchedRoute) is request.route


def test_request_service_outside_of_a_request():
    registry = Registry()
    register_request_services(registry, Request)
    with Request(create_environ("name")).bind(registry):
        pass
    # The registry is known, but not the request.
    with Container(registry) as container:
        with pytest.raises(ServiceNotFoundError):
            container.get(Request)
