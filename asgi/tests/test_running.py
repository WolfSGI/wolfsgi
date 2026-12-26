"""The tests of an application, as the README shows them."""
import pytest
from httpx import AsyncClient
from httpx_ws import WebSocketDisconnect, aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport
from kettu.exceptions import HTTPError
from wolfsgi.asgi import Application, Response, WebSocketResponse
from wolfsgi.asgi.lifespan import running


pytestmark = pytest.mark.anyio


@pytest.fixture
def log():
    return []


@pytest.fixture
def app(log):
    app = Application()
    app.events.lifecycle.on_init.connect(
        lambda sender: log.append("started"), weak=False)

    async def stop():
        log.append("stopped")

    app.services.register_value(int, 12, on_registry_close=stop)

    @app.resolver.router.register("/")
    async def number(request):
        return Response(200, str(await request.aget(int)))

    @app.resolver.router.register("/chat")
    async def chat(request):
        async def talk(socket):
            async for message in socket:
                if message == "leave":
                    return
                await socket.send(f"heard: {message}")
            log.append("client left")
        return WebSocketResponse(talk)

    @app.resolver.router.register("/refused")
    async def refused(request):
        raise HTTPError(401)

    return app


@pytest.fixture
async def client(app):
    async with running(app), AsyncClient(
            transport=ASGIWebSocketTransport(app),
            base_url="http://test") as client:
        yield client


async def test_running(app, log):
    async with running(app) as same:
        assert same is app and log == ["started"]
    assert log == ["started", "stopped"]


async def test_running_with_a_failure(app, log):
    """The application is stopped, whatever happens in the test."""
    with pytest.raises(KeyError):
        async with running(app):
            raise KeyError()
    assert log == ["started", "stopped"]


async def test_failed_start(app, log):
    def fail(sender):
        raise RuntimeError("No database.")

    app.events.lifecycle.on_init.connect(fail)
    with pytest.raises(RuntimeError, match="No database"):
        async with running(app):
            pytest.fail("It should not be started.")
    assert log[-1] == "stopped"


async def test_without_lifespan():
    async def app(scope, receive, send):
        assert scope["type"] == "http"

    async with running(app) as same:
        assert same is app


async def test_request(client, log):
    assert (await client.get("/")).text == "12"
    assert log == ["started"]


async def test_websocket(client, log):
    async with aconnect_ws("/chat", client) as socket:
        for message in ("one", "two"):
            await socket.send_text(message)
            assert await socket.receive_text() == f"heard: {message}"


async def test_websocket_closed_by_the_application(client):
    async with aconnect_ws("/chat", client) as socket:
        await socket.send_text("leave")
        with pytest.raises(WebSocketDisconnect) as closed:
            await socket.receive_text()
    assert closed.value.code == 1000


async def test_refused_websocket(client):
    with pytest.raises(WebSocketDisconnect) as refused:
        async with aconnect_ws("/refused", client):
            pass
    assert refused.value.code == 1008


async def test_mounted_websocket(app, log):
    outer = Application()
    outer.sinks["/inner"] = app
    async with running(outer), AsyncClient(
            transport=ASGIWebSocketTransport(outer),
            base_url="http://test") as client:
        async with aconnect_ws("/inner/chat", client) as socket:
            await socket.send_text("one")
            assert await socket.receive_text() == "heard: one"
    assert log == ["started", "client left", "stopped"]
