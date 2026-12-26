"""The only example for an ASGI server. Its data are in a temporary folder."""
import asyncio
import socket
import subprocess
import sys
import time
import httpx
import pytest
from pathlib import Path
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect


EXAMPLES = Path(__file__).parent.parent.resolve()


@pytest.fixture(scope="module")
def server():
    """The address of the example, served as `example.py` does."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "example.py", "api",
         "--host", "127.0.0.1", "--port", str(port)], cwd=EXAMPLES)
    try:
        for _ in range(100):
            try:
                httpx.get(f"http://127.0.0.1:{port}/slow")
                break
            except httpx.TransportError:
                time.sleep(0.1)
        yield f"127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(10)


@pytest.fixture(scope="module")
def client(server):
    with httpx.Client(base_url=f"http://{server}") as client:
        assert client.get("/heroes").status_code == 401
        assert client.post("/login", json={}).status_code == 400
        ana = {"name": "ana", "password": "secret"}
        assert client.post("/login", json=ana).status_code == 401
        assert client.post("/accounts", json=ana).status_code == 201
        taken = client.post("/accounts", json=ana)
        assert taken.status_code == 409
        assert taken.json()["detail"] == "It already exists."
        assert client.post(
            "/login", json={**ana, "password": "no"}).status_code == 401
        assert client.post("/login", json=ana).status_code == 200
        yield client


def test_sql(client):
    created = client.post("/heroes", json={"name": "Zorro"})
    assert created.status_code == 201
    assert created.json() in client.get("/heroes").json()
    # The sync SQL session, in a thread.
    assert client.get("/statistics").json() == {"heroes": 1, "user": "ana"}


def test_cors(client):
    for path in ("/heroes", "/unknown"):
        headers = client.get(path).headers
        assert headers["access-control-allow-credentials"] == "true"


def test_upload(client):
    size = 3_000_000
    response = client.post("/upload", files={"file": ("a", b"x" * size)})
    assert response.json() == {"file": size}


def test_events(client):
    with client.stream("GET", "/clock") as response:
        assert response.headers["content-type"] == "text/event-stream"
        assert next(response.iter_lines()).startswith("data: ")


def test_websocket(server, client):
    headers = {"Cookie": f"sid={client.cookies['sid']}"}

    with connect(
            f"ws://{server}/chat", origin="http://localhost:3000",
            additional_headers=headers) as chat:
        chat.send("hello")
        assert chat.recv() == "ana: hello"

    def refusal(path, **options):
        with pytest.raises(InvalidStatus) as refused:
            connect(f"ws://{server}{path}", **options)
        return refused.value.response.status_code

    assert refusal("/chat") == 401
    assert refusal("/unknown", additional_headers=headers) == 404
    assert refusal(
        "/chat", additional_headers=headers, origin="http://evil.test") == 403
    assert client.get("/chat").status_code == 426


def test_many_at_the_same_time(server, client):
    async def main():
        limits = httpx.Limits(max_connections=200)
        async with httpx.AsyncClient(
                limits=limits, timeout=30, cookies=client.cookies) as many:
            start = time.perf_counter()
            responses = await asyncio.gather(*(
                many.get(f"http://{server}/slow") for _ in range(200)))
            return responses, time.perf_counter() - start

    responses, elapsed = asyncio.run(main())
    assert {response.status_code for response in responses} == {200}
    # One after the other, they would take 20 seconds.
    assert elapsed < 5
