from webtest import TestApp
from wolfsgi.wsgi import Application, Response
from wolfsgi.core.resolvers.routing import RouteResolver


def test_application_is_only_equal_to_itself():
    resolver = RouteResolver()
    first, second = Application(resolver=resolver), Application(
        resolver=resolver)
    assert first == first
    assert first != second
    assert {first: 1, second: 2}[second] == 2


def test_default_resolver():
    first, second = Application(), Application()
    assert isinstance(first.resolver, RouteResolver)
    # Each application has its own routes.
    assert first.resolver is not second.resolver

    @first.resolver.router.register("/")
    def index(request):
        return Response.html("first")

    assert TestApp(first).get("/").text == "first"
    TestApp(second).get("/", status=404)
