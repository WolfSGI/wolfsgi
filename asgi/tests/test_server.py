"""On a real server: granian."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import httpx
from contextlib import contextmanager
from pathlib import Path
from websockets.sync.client import connect


HERE = Path(__file__).parent.parent


@contextmanager
def serve(target, page):
    """Its address, its process and its output, once the page can be read."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    path = os.pathsep.join(
        str(HERE / folder) for folder in ("src", "tests", "../core/src"))
    output = tempfile.TemporaryFile("w+")
    process = subprocess.Popen(
        [sys.executable, "-m", "granian", "--interface", "asgi",
         "--port", str(port), target], stdout=output,
        cwd=HERE, env={**os.environ, "PYTHONPATH": path})
    try:
        for _ in range(100):
            try:
                httpx.get(f"http://127.0.0.1:{port}{page}")
                break
            except httpx.TransportError:
                time.sleep(0.1)
        yield f"127.0.0.1:{port}", process, output
    finally:
        process.terminate()
        process.wait(10)
        output.close()


def test_mounts():
    """Behind a proxy, with the lifespan of what is mounted."""
    with serve("mounted:app", "/me") as (address, process, output):
        with httpx.Client(base_url=f"http://{address}") as client:
            assert client.get("/api/service/a").json() == [
                "/api/service/a", "/api/service", "service"]
            assert client.get("/simple").status_code == 204
            assert client.get("/api/unknown").status_code == 404
            assert client.get(
                "/me", headers={"Host": "evil.test"}).status_code == 400
            assert client.get("/me", headers={
                "X-Forwarded-For": "203.0.113.7",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "example.com",
                "X-Forwarded-Prefix": "/site",
            }).json() == ["203.0.113.7", "https://example.com/site"]
            content = (HERE / "tests" / "mounted.py").read_bytes()
            assert client.get("/source").content == content
            part = client.get("/source", headers={"Range": "bytes=5-9"})
            assert (part.status_code, part.content) == (206, content[5:10])
            refused = client.get("/source", headers={"Range": "bytes=99999-"})
            assert (refused.status_code, refused.content) == (416, b"")
            assert client.head(
                "/source", headers={"Range": "bytes=5-9"}).status_code == 200
        with connect(f"ws://{address}/api/service/chat") as chat:
            assert chat.recv() == "/api/service"
        process.terminate()
        process.wait(10)
        output.seek(0)
        assert "The service is stopped." in output.read()
