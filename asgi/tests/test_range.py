"""What wolf decides, sent by ASGI. Its own tests have all the cases."""
import asyncio
import pytest
from io import BytesIO
from httpx import ASGITransport, AsyncClient
from wolfsgi.asgi import FileWrapperResponse, Application
from wolfsgi.asgi.sending import read_file


pytestmark = pytest.mark.anyio

CONTENT = b"0123456789"


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "file"
    path.write_bytes(CONTENT)
    return path


async def get(response, method="GET", **headers):
    app = Application()

    @app.resolver.router.register("/")
    async def file(request):
        return response

    async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test") as client:
        return await client.request(method, "/", headers=headers)


@pytest.mark.parametrize("asked, first, last", (
    ("bytes=0-0", 0, 0),
    ("bytes=2-6", 2, 6),
    ("bytes=7-", 7, 9),
    ("bytes=-3", 7, 9),
    ("bytes=0-3,4-6", 0, 6),
))
async def test_part(path, asked, first, last):
    answer = await get(
        FileWrapperResponse(path, block_size=2), Range=asked)
    assert answer.status_code == 206
    assert answer.content == CONTENT[first:last + 1]
    assert answer.headers["content-range"] == f"bytes {first}-{last}/10"
    assert answer.headers.get_list("content-length") == [
        str(last - first + 1)]


async def test_not_satisfiable(path):
    answer = await get(FileWrapperResponse(path), Range="bytes=10-")
    assert (answer.status_code, answer.content) == (416, b"")
    assert answer.headers["content-range"] == "bytes */10"
    assert answer.headers["content-length"] == "0"
    assert answer.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("asked", ("", "bytes=a-b", "bytes=0-1,5-6"))
async def test_whole_file(path, asked):
    answer = await get(
        FileWrapperResponse(path, block_size=2), Range=asked)
    assert (answer.status_code, answer.content) == (200, CONTENT)
    assert answer.headers["accept-ranges"] == "bytes"


async def test_block_size(path):
    blocks = read_file(FileWrapperResponse(path, block_size=4))
    assert [block async for block in blocks] == [b"0123", b"4567", b"89"]


async def test_head(path):
    """Range is only defined for GET."""
    answer = await get(FileWrapperResponse(path), "HEAD", Range="bytes=0-1")
    assert (answer.status_code, answer.content) == (200, b"")
    assert answer.headers["content-length"] == "10"


async def test_if_range(path):
    for version, status in (('"v1"', 206), ('"v2"', 200)):
        response = FileWrapperResponse(path, headers={"ETag": '"v1"'})
        answer = await get(
            response, **{"Range": "bytes=0-1", "If-Range": version})
        assert answer.status_code == status


async def test_bytesio():
    file = BytesIO(b"---" + CONTENT)
    file.read(3)
    answer = await get(FileWrapperResponse(
        file, headers={"Accept-Ranges": "bytes"}), Range="bytes=2-3")
    assert (answer.status_code, answer.content) == (206, b"23")
    assert file.closed
    answer = await get(
        FileWrapperResponse(BytesIO(CONTENT)), Range="bytes=2-3")
    assert (answer.status_code, answer.content) == (200, CONTENT)


@pytest.mark.parametrize("method, asked, status, content", (
    ("GET", "bytes=2-3", 206, b"23"),
    ("GET", "bytes=10-", 416, b""),
    ("GET", "", 200, CONTENT),
    ("HEAD", "", 200, b""),
))
async def test_open_file(path, method, asked, status, content):
    """It is closed, whatever is sent."""
    file = path.open("rb")
    answer = await get(FileWrapperResponse(
        file, headers={"Accept-Ranges": "bytes"}), method, Range=asked)
    assert (answer.status_code, answer.content) == (status, content)
    assert file.closed


async def test_not_modified_closes_the_open_file(path):
    file = path.open("rb")
    assert (await get(FileWrapperResponse(file, 304))).status_code == 304
    assert file.closed


async def test_not_modified_without_the_file(path):
    path.unlink()
    assert (await get(FileWrapperResponse(path, 304))).status_code == 304


async def test_client_leaves(path, monkeypatch):
    """The file is closed at once, and the rest is not read."""
    file = path.open("rb")
    monkeypatch.setattr(type(path), "open", lambda self, mode: file)
    app = Application()

    @app.resolver.router.register("/")
    async def send_file(request):
        return FileWrapperResponse(path, block_size=2)

    received, sent = asyncio.Event(), []

    async def receive():
        await received.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message.get("body"))
        if sent[-1]:
            received.set()
            await asyncio.sleep(3600)  # The client reads nothing more.

    await asyncio.wait_for(app({
        "type": "http", "method": "GET", "path": "/", "query_string": b"",
        "headers": [(b"host", b"test"), (b"range", b"bytes=1-8")],
    }, receive, send), 5)
    assert file.closed
    assert sent[:2] == [None, b"12"]
