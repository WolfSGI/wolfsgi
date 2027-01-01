"""For a real server: what is mounted, behind a proxy.

The mounted applications know nothing of wolf.
"""
import json
from pathlib import Path
from kettu.proxy import TrustedProxies
from wolfsgi.asgi import FileWrapperResponse, Response, Application, Mapping
from wolfsgi.asgi.hosts import TrustedHosts
from wolfsgi.asgi.proxy import ProxyMiddleware


async def service(scope, receive, send):
    if scope["type"] == "lifespan":
        await receive()
        scope["state"]["name"] = "service"
        await send({"type": "lifespan.startup.complete"})
        await receive()
        print("The service is stopped.", flush=True)
        await send({"type": "lifespan.shutdown.complete"})
    elif scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.accept"})
        await send({"type": "websocket.send", "text": scope["root_path"]})
        await send({"type": "websocket.close"})
    else:
        found = [scope["path"], scope["root_path"], scope["state"]["name"]]
        await send({
            "type": "http.response.start", "status": 200, "headers": []})
        await send({
            "type": "http.response.body", "body": json.dumps(found).encode()})


async def without_lifespan(scope, receive, send):
    assert scope["type"] == "http"
    await send({
        "type": "http.response.start", "status": 204, "headers": []})
    await send({"type": "http.response.body"})


main = Application()
main.sinks["/api"] = Mapping({"/service": service})
main.sinks["/simple"] = without_lifespan


@main.resolver.router.register("/me")
async def me(request):
    return Response.json([request.remote_addr, request.application_uri])


@main.resolver.router.register("/source")
async def source(request):
    return FileWrapperResponse(Path(__file__))


app = ProxyMiddleware(
    TrustedHosts(main, hosts=("127.0.0.1", "example.com")),
    TrustedProxies(x_host=1, x_prefix=1))
