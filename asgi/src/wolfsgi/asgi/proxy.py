import re
from kettu.proxy import TrustedProxies
from wolfsgi.asgi.request import Headers
from wolfsgi.asgi.types import Receive, Scope, Send


# What the server gave, kept before it is replaced.
CANONICAL = ("client", "scheme", "path", "raw_path", "root_path", "headers")

WEBSOCKET_SCHEMES = {"http": "ws", "https": "wss"}


class ProxyMiddleware:
    """Restore what the client sent to the proxy, around any ASGI application.

    Only use it behind a proxy that sets the `X-Forwarded-*` headers. `trusted`
    tells how many proxies add a value to each of them.
    """

    def __init__(
            self, app, trusted: TrustedProxies = TrustedProxies()) -> None:
        self.app = app
        self.trusted = trusted

    async def __call__(
            self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "lifespan":
            scope = self.adapt(scope)
        await self.app(scope, receive, send)

    def adapt(self, scope: Scope) -> Scope:
        headers = Headers(scope)
        adapted = {**scope, "proxymiddleware.canonical": {
            name: scope.get(name) for name in CANONICAL}}

        forwarded = self.trusted.read(headers)

        if forwarded.client:
            adapted["client"] = (forwarded.client, 0)  # Its port is unknown.

        if scheme := forwarded.scheme:
            if scope["type"] == "websocket":
                scheme = WEBSOCKET_SCHEMES.get(scheme, scheme)
            adapted["scheme"] = scheme

        host = forwarded.host or headers.get("Host")
        if host and (forwarded.host or forwarded.port):
            if forwarded.port:
                host = f"{re.sub(r':[0-9]*$', '', host)}:{forwarded.port}"
            adapted["headers"] = [
                *(header for header in scope["headers"]
                  if header[0].lower() != b"host"),
                (b"host", host.encode("latin-1"))]

        if (prefix := forwarded.prefix) is not None:
            # The proxy removed it, but the path has to start with it.
            adapted["root_path"] = prefix
            adapted["path"] = prefix + scope["path"]
            if scope.get("raw_path"):
                adapted["raw_path"] = (
                    prefix.encode("latin-1") + scope["raw_path"])

        return adapted
