"""`@responds` in an API, with WSGI and with ASGI."""
import pytest
from openapi_spec_validator import validate
from pydantic import BaseModel
from test_both import KINDS, Point
from wolfsgi.core import formats
from wolfsgi.core.resolvers import APIView
from wolfsgi.openapi import Model, OpenAPI, openapi, validated


class Out(BaseModel):
    x: int


class Row(Point):
    notes: str = "private"


class Taken(BaseModel):
    by: str


@pytest.fixture(params=KINDS)
def kind(request):
    create, (ondemand, responds), client, _ = KINDS[request.param]
    app = create()
    return app, ondemand, responds, client(app)


def describe(app, call):
    app.use(OpenAPI(title="Test", version="1", docs="/docs"))
    document = call("GET", "/openapi.json").json()
    validate(document)
    assert document["paths"].keys().isdisjoint(("/docs", "/openapi.json"))
    return document["paths"]


def test_several_statuses(kind):
    """A PUT that creates, changes or empties: a 201, a 200 or a 204."""
    app, ondemand, responds, call = kind
    response_cls = app.request_cls.response_cls
    stored = {}

    @app.resolver.router.register("/points/{name}", methods=["PUT"])
    @responds(Model, type=Out, status=201, responses={
        200: Out, 204: "Nothing is left.", 409: Taken, 201: "Created."})
    @validated
    @ondemand
    def put(name: str, point: Point) -> Row | response_cls:
        if point.x == 0:
            return response_cls(204)
        row, known = Row(x=point.x), name in stored
        stored[name] = row
        if known:
            return response_cls.json(
                Out.model_validate(row, from_attributes=True).model_dump())
        return row

    created = call("PUT", "/points/a", json={"x": 1})
    assert (created.status_code, created.json()) == (201, {"x": 1})
    changed = call("PUT", "/points/a", json={"x": 2})
    # Converted by the view: the notes are not sent.
    assert (changed.status_code, changed.json()) == (200, {"x": 2})
    assert changed.headers["content-type"] == "application/json"
    assert call("PUT", "/points/a", json={"x": 0}).status_code == 204

    responses = describe(app, call)["/points/{name}"]["put"]["responses"]
    body = {"application/json": {
        "schema": {"$ref": "#/components/schemas/Out"}}}
    assert responses["200"]["content"] == body
    assert responses["201"] == {"description": "Created.", "content": body}
    assert responses["204"] == {"description": "Nothing is left."}
    assert responses["409"]["content"]["application/json"]["schema"]


def test_two_formats(kind):
    """The same view, on two routes."""
    app, ondemand, responds, call = kind
    route = app.resolver.router.register

    @validated
    @ondemand
    def points(limit: int = 2):
        return [{"x": x} for x in range(limit)]

    route("/points")(responds(formats.JSON)(points))
    route("/points.csv")(responds(formats.CSV, columns=["x"])(points))

    @route("/page")
    @responds(formats.Raw, content_type="text/html")
    def page(request):
        return "<p>A fragment can be a part of the API.</p>"

    @route("/home")
    @openapi(hidden=True)
    @responds(formats.Raw, content_type="text/html")
    def home(request):
        return "<p>Not this page.</p>"

    @route("/nothing")
    def nothing(request):
        """It declares nothing."""

    assert call("GET", "/points?limit=1").json() == [{"x": 0}]
    assert call("GET", "/points.csv?limit=1").text == "x\r\n0\r\n"
    assert call("GET", "/points.csv?limit=a").status_code == 422
    paths = describe(app, call)
    assert paths.keys() == {"/points", "/points.csv", "/page"}
    assert paths["/page"]["get"]["responses"]["200"]["content"].keys() == {
        "text/html"}
    assert "application/json" in paths["/points"]["get"][
        "responses"]["200"]["content"]
    assert "text/csv;charset=utf-8" in paths["/points.csv"]["get"][
        "responses"]["200"]["content"]


def test_pydantic_alone(kind):
    """Without `Model`: the view writes its JSON, and tells its type."""
    app, ondemand, responds, call = kind

    @app.resolver.router.register("/raw")
    @responds(formats.Raw, content_type="application/json",
              responses={200: Out})
    @ondemand
    def show() -> str:
        return Out.model_validate(
            Row(x=1), from_attributes=True).model_dump_json()

    assert call("GET", "/raw").json() == {"x": 1}
    assert describe(app, call)["/raw"]["get"]["responses"]["200"]["content"][
        "application/json"]["schema"]


def test_api_view(kind):
    """A method replaces what the class tells."""
    app, ondemand, responds, call = kind

    @app.resolver.router.register("/points")
    @openapi(tags=["points"], deprecated=True)
    class Points(APIView):

        @responds(Model, type=Out)
        @validated
        @ondemand
        def GET(self, x: int) -> Point:
            return Point(x=x)

        @openapi(deprecated=False)
        @responds(Model, type=Out, status=201)
        @validated
        @ondemand
        def POST(self, point: Point) -> Point:
            return point

    assert call("GET", "/points?x=1").json() == {"x": 1}
    assert call("POST", "/points", json={"x": 1}).status_code == 201
    assert {
        method: (described["tags"], described["deprecated"])
        for method, described in describe(app, call)["/points"].items()
    } == {"get": (["points"], True), "post": (["points"], False)}


def test_hidden_class(kind):
    """One of its methods can still be described."""
    app, ondemand, responds, call = kind

    @app.resolver.router.register("/points")
    @openapi(hidden=True)
    class Points(APIView):

        @responds(formats.JSON)
        def GET(self, request):
            """Hidden."""

        @openapi(hidden=False)
        @responds(None, status=204)
        def DELETE(self, request):
            """Described."""

    assert describe(app, call)["/points"].keys() == {"delete"}


def test_the_view_can_still_be_called(kind):
    """What a type checker sees is what it returns."""
    _, _, responds, _ = kind

    def view(request) -> Row:
        return Row(x=1)

    assert responds(Model, type=Out)(view).__wrapped__(None) == Row(x=1)
