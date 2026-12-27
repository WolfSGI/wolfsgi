import asyncio
import pytest
from wolfsgi.asgi import Application
from wolfsgi.asgi.events import EventStream, sse


def test_format():
    assert sse("a") == b"data: a\n\n"
    assert sse("") == b"data: \n\n"
    assert sse({"a": "é\n"}) == 'data: {"a":"é\\n"}\n\n'.encode()
    assert sse("a\r\nb\rc\n\u2028d") == (
        "data: a\ndata: b\ndata: c\ndata: \u2028d\n\n".encode())
    assert sse(b"a", event="price", id=4, retry=500) == (
        b"data: a\nevent: price\nid: 4\nretry: 500\n\n")
    for name in ("event", "id"):
        with pytest.raises(ValueError):
            sse("a", **{name: "a\ndata: b"})


def run(events, leave=None, **options):
    """What is sent, until the end or until the client leaves."""
    app, sent = Application(), []

    @app.resolver.router.register("/")
    async def view(request):
        return EventStream(events(), **options)

    async def main():
        async def receive():
            await asyncio.sleep(3600 if leave is None else leave)
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        await app({
            "type": "http", "method": "GET", "path": "/", "root_path": "",
            "query_string": b"", "headers": [], "scheme": "http",
            "server": ("test", 80), "client": ("test", 1)}, receive, send)

    asyncio.run(asyncio.wait_for(main(), 5))
    return dict(sent[0]["headers"]), [part["body"] for part in sent[1:]]


def test_headers():
    async def events():
        yield sse("a")

    headers, body = run(events, headers={"Cache-Control": "no-cache"})
    headers = {name.lower(): value for name, value in headers.items()}
    assert headers[b"content-type"] == b"text/event-stream"
    assert headers[b"cache-control"] == b"no-cache"
    assert headers[b"x-accel-buffering"] == b"no"
    assert body == [b"data: a\n\n", b""]


def test_keep_alive():
    """The generator is neither cancelled nor moved to another task."""
    tasks = set()

    async def events():
        for name in "ab":
            await asyncio.sleep(0.25)
            tasks.add(asyncio.current_task())
            yield sse(name)

    body = run(events, keep_alive=0.1)[1]
    assert [part for part in body if part != b":\n\n"] == [
        b"data: a\n\n", b"data: b\n\n", b""]
    # Before the first event, and between the two.
    assert body[0] == b":\n\n" == body[body.index(b"data: b\n\n") - 1]
    assert len(tasks) == 1


def test_client_leaves():
    log = []

    async def events():
        try:
            yield sse("a")
            await asyncio.sleep(3600)
        finally:
            await asyncio.sleep(0)
            log.append("closed")

    body = run(events, leave=0.25, keep_alive=0.1)[1]
    assert log == ["closed"]
    assert body[:3] == [b"data: a\n\n", b":\n\n", b":\n\n"]


def test_error():
    async def events():
        yield sse("a")
        raise LookupError("broken")

    with pytest.raises(LookupError):
        run(events, keep_alive=0.1)


def test_sync_generator():
    assert run(lambda: iter([sse("a")]))[1] == [b"data: a\n\n", b""]
