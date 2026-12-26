"""The same views, with WSGI and with ASGI."""
import asyncio
from datetime import date
from enum import Enum
from typing import Annotated, Literal
import pytest
from httpx import ASGITransport, AsyncClient, Client, WSGITransport
from openapi_spec_validator import validate
from pydantic import BaseModel, Field
from wolfsgi import asgi, wsgi
from wolfsgi.asgi import decorators as asgi_decorators
from wolfsgi.core import decorators as core_decorators
from wolfsgi.core.request import BaseRequest
from wolfsgi.core.resolvers import APIView, Params
from wolfsgi.core.resolvers.routing import RouteResolver
from wolfsgi.openapi import Model, OpenAPI, openapi, validated


class Point(BaseModel):
    # orjson reads an integer of more than 64 bits as a float.
    x: int = Field(ge=-2**63, lt=2**63)
    y: int = Field(0, ge=-2**63, lt=2**63)


class Moved(BaseModel):
    x: int
    y: int


class Tree(BaseModel):
    name: str
    children: list["Tree"] = []


def add_views(app, tools):
    ondemand, responds = tools
    route = app.resolver.router.register

    @route("/move/{by:digit}", methods=["POST"])
    @responds(Model, type=Moved)
    @validated
    @ondemand
    def move(
            by: int, point: Point, request: BaseRequest,
            twice: bool = False) -> Moved:
        assert request.method == "POST"
        return Moved(x=point.x + by * (1 + twice), y=point.y)

    @route("/points/{name}/{kind:digit}")
    class Points(APIView):

        @responds(Model, type=dict[str, str])
        @validated
        @ondemand
        def GET(self, name: str) -> dict[str, str]:
            return {"name": name, "view": type(self).__name__}

        @responds(None, status=204)
        @validated
        @ondemand
        def DELETE(self, name: str) -> None:
            """Nothing to answer."""

    @route("/tree", methods=["POST"])
    @responds(Model, type=Tree)
    @validated
    @ondemand
    def tree(tree: Tree) -> Tree:
        return tree

    @route("/wrong")
    @responds(Model, type=Point)
    @ondemand
    def wrong() -> Point:
        return {"x": "nothing"}

    @route("/page")
    def page(request):
        return request.response_cls.html("Not described.")

    app.use(OpenAPI(title="Points", version="1", members={"info": {"summary": "Both"}}))
    return app


def with_wsgi(app):
    def call(method, path, **options):
        with Client(transport=WSGITransport(app),
                    base_url="http://test") as client:
            return client.request(method, path, **options)
    return call


def with_asgi(app):
    async def send(method, path, options):
        async with AsyncClient(transport=ASGITransport(app),
                               base_url="http://test") as client:
            return await client.request(method, path, **options)
    return lambda method, path, **options: asyncio.run(
        send(method, path, options))


KINDS = {
    "wsgi": (
        lambda: wsgi.Application(resolver=RouteResolver()),
        (core_decorators.ondemand, core_decorators.responds),
        with_wsgi, wsgi.Mapping),
    "asgi": (
        asgi.Application,
        (asgi_decorators.ondemand, asgi_decorators.responds),
        with_asgi, asgi.Mapping),
}


@pytest.fixture(params=KINDS)
def kind(request):
    return KINDS[request.param]


@pytest.fixture
def call(kind):
    create, ondemand, client, _ = kind
    return client(add_views(create(), ondemand))


def test_views(call):
    assert call("POST", "/move/2", json={"x": 1}).json() == {"x": 3, "y": 0}
    assert call("POST", "/move/2?twice=yes", json={"x": 1}).json()["x"] == 5
    assert call("GET", "/points/a/1").json() == {
        "name": "a", "view": "Points"}
    deleted = call("DELETE", "/points/a/1")
    assert (deleted.status_code, deleted.content) == (204, b"")
    nested = {"name": "a", "children": [{"name": "b", "children": []}]}
    assert call("POST", "/tree", json=nested).json() == nested


def test_errors(call):
    refused = call("POST", "/move/2?twice=x", json={"y": "z"})
    assert refused.status_code == 422
    assert refused.headers["content-type"] == "application/problem+json"
    assert sorted(
        (error["in"], error.get("pointer") or error.get("name"))
        for error in refused.json()["errors"]
    ) == [("body", "#/x"), ("body", "#/y"), ("query", "twice")]
    # A mistake of the view is not one of the client.
    assert call("GET", "/wrong").status_code == 500


def test_an_invalid_request_has_no_service(kind):
    make_app, tools, make_call, _ = kind
    opened = []

    class Database:
        def __init__(self):
            opened.append(self)

    app = make_app()
    app.services.register_factory(Database, Database)

    @app.resolver.router.register("/points", methods=["POST"])
    @tools[1](None, status=204)
    @validated
    @tools[0]
    def add(point: Point, database: Database) -> None:
        """Nothing to answer."""

    call = make_call(app)
    assert call("POST", "/points", json={"x": "a"}).status_code == 422
    assert not opened
    assert call("POST", "/points", json={"x": 1}).status_code == 204
    assert len(opened) == 1


def test_without_services(kind):
    """`validated` is enough: the view is given the request, as usual."""
    create, (_, responds), client, _ = kind
    app = create()

    @app.resolver.router.register("/pages/{name}")
    @responds(Model, type=list)
    @validated
    def show(request, name: str, limit: int = 20) -> list:
        return [request.method, name, limit]

    call = client(app)
    assert call("GET", "/pages/a?limit=5").json() == ["GET", "a", 5]
    assert call("GET", "/pages/a").json() == ["GET", "a", 20]
    assert call("GET", "/pages/a?limit=x").status_code == 422


def test_document(call):
    document = call("GET", "/openapi.json").json()
    validate(document)
    assert "/page" not in document["paths"]
    assert "servers" not in document
    points = document["paths"]["/points/{name}/{kind}"]
    assert points["get"]["operationId"] == "Points_GET"
    assert points["delete"]["responses"]["204"] == {
        "description": "No Content"}
    # Not declared by the view: the route tells its type.
    assert points["get"]["parameters"][1]["schema"] == {"type": "integer"}


def test_mounted(kind):
    create, ondemand, client, mapping = kind
    call = client(mapping({"/v1": add_views(create(), ondemand)}))
    document = call("GET", "/v1/openapi.json").json()
    assert document["servers"] == [{"url": "/v1"}]
    assert "/tree" in document["paths"]
    assert call("GET", "/v1/points/a/1").status_code == 200


def test_websocket():
    """The handshake is a GET: its query is validated, and described."""
    app = asgi.Application()

    @app.resolver.router.register("/chat")
    @openapi(responses={101: "Talk."})
    @validated
    async def chat(request, room: int) -> asgi.WebSocketResponse:
        async def talk(socket):
            await socket.send(f"room {room + 1}")
        return asgi.WebSocketResponse(talk)

    app.use(OpenAPI(title="Chat", version="1"))

    async def connect(query):
        sent = []

        async def receive():
            return {"type": "websocket.connect"}

        async def send(message):
            sent.append(message)

        await app({
            "type": "websocket", "path": "/chat", "query_string": query,
            "headers": [], "extensions": {"websocket.http.response": {}},
        }, receive, send)
        return sent

    assert asyncio.run(connect(b"room=2"))[1]["text"] == "room 3"
    assert asyncio.run(connect(b"room=x"))[0]["status"] == 422
    document = with_asgi(app)("GET", "/openapi.json").json()
    validate(document)
    assert document["paths"]["/chat"]["get"]["responses"].keys() == {
        "101", "422"}


def test_kinds_of_types(kind):
    """What is a value, a model, or a service."""
    create, (ondemand, responds), client, _ = kind
    app = create()
    route = app.resolver.router.register

    class Color(Enum):
        RED = "red"

    class Settings(dict):
        pass

    type Size = Annotated[int, Field(le=100)]
    app.services.register_value(Settings, Settings(unit="cm"))

    @route("/{day}", methods=["GET", "POST"])
    @responds(Model, type=list)
    @validated
    @ondemand
    def show(
            day: date, settings: Settings, point: Point,
            order: Literal["up", "down"] = "up", color: Color | None = None,
            size: Size = 10, tags: list[str] = ()) -> list:
        return [day, settings["unit"], point, order, color, size, tags]

    call = client(app)
    point = {"x": 1, "y": 0}
    # Without a body, the model is the query. A Content-Type changes nothing.
    assert call("GET", "/2026-12-26?x=1&color=red&tags=a&tags=b", headers={
        "Content-Type": "application/json"}).json() == [
        "2026-12-26", "cm", point, "up", "red", 10, ["a", "b"]]
    assert call(
        "POST", "/2026-12-26?order=down&size=5", json={"x": 1}
    ).json() == ["2026-12-26", "cm", point, "down", None, 5, []]
    refused = call("POST", "/x?order=no&size=500", json={}).json()["errors"]
    assert [(error["in"], error.get("name", error.get("pointer")))
            for error in refused] == [
        ("path", "day"), ("body", "#/x"), ("query", "order"),
        ("query", "size")]

    app.use(OpenAPI(title="Kinds", version="1"))
    document = client(app)("GET", "/openapi.json").json()
    validate(document)
    described = document["paths"]["/{day}"]
    assert "requestBody" in described["post"]
    assert "requestBody" not in described["get"]


def test_what_the_view_does_not_tell(kind):
    create, (ondemand, responds), client, _ = kind
    app = create()

    type Limit = Annotated[
        int, Field(ge=1, le=100, description="At most.")]

    class Conflict(BaseModel):
        taken_by: str

    def middleware(handler):
        def wrapper(request, *args, **kwargs):
            return handler(request, *args, **kwargs)
        return wrapper

    @app.resolver.router.register("/seats", pipeline=(middleware,))
    @openapi(tags=["seats"])
    @responds(Model, type=int, responses={
        404: "No such seat.", 409: Conflict})
    @validated
    @ondemand
    def seats(limit: Limit = 20) -> int:
        return limit

    @app.resolver.router.register("/raw/{name}", methods=["POST"])
    @ondemand
    @openapi(requestBody={"content": {"text/csv": {}}})
    def raw(params: Params, request: BaseRequest):
        """Everything by hand."""
        return request.response_cls(200, params["name"])

    # The routes are merged with others, and still described.
    app.resolver.router |= type(app.resolver.router)()
    app.use(OpenAPI(title="Seats", version="1"))
    call = client(app)
    assert call("GET", "/seats").json() == 20
    # What is described is checked.
    assert call("GET", "/seats?limit=101").status_code == 422
    document = call("GET", "/openapi.json").json()
    validate(document)
    described = document["paths"]["/seats"]["get"]
    assert described["tags"] == ["seats"]
    assert described["parameters"][0]["schema"] | (
        document["components"]["schemas"]["Limit"]) == {
        "type": "integer", "minimum": 1, "maximum": 100, "default": 20,
        "description": "At most.", "$ref": "#/components/schemas/Limit"}
    by_hand = document["paths"]["/raw/{name}"]["post"]
    assert by_hand["requestBody"]["content"] == {"text/csv": {}}
    assert by_hand["summary"] == "Everything by hand."
    assert call("POST", "/raw/a").text == "a"
    assert described["responses"]["404"]["description"] == "No such seat."
    assert described["responses"]["409"]["content"]
