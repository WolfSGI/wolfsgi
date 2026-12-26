import re
from wolfsgi.core.proxy import BaseProxyMiddleware
from wolfsgi.asgi.request import Headers
from wolfsgi.asgi.types import Receive, Scope, Send


# What the server gave, kept before it is replaced.
CANONICAL = ("client", "scheme", "path", "raw_path", "root_path", "headers")

WEBSOCKET_SCHEMES = {"http": "ws", "https": "wss"}


class ProxyMiddleware(BaseProxyMiddleware):
    """The one of wolf, around any ASGI application.

    Only use it behind a proxy that sets the `X-Forwarded-*` headers. The
    arguments tell how many proxies add a value to each of them.
    """

    async def __call__(
            self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "lifespan":
            scope = self.adapt(scope)
        await self.app(scope, receive, send)

    def adapt(self, scope: Scope) -> Scope:
        headers = Headers(scope)
        adapted = {**scope, "proxymiddleware.canonical": {
            name: scope.get(name) for name in CANONICAL}}

        def forwarded(trusted: int, name: str) -> str | None:
            return self.get_value(
                trusted, headers.get(f"X-Forwarded-{name}"))

        if x_for := forwarded(self.x_for, "For"):
            adapted["client"] = (x_for, 0)  # Its port is unknown.

        if x_proto := forwarded(self.x_proto, "Proto"):
            if scope["type"] == "websocket":
                x_proto = WEBSOCKET_SCHEMES.get(x_proto, x_proto)
            adapted["scheme"] = x_proto

        x_host = forwarded(self.x_host, "Host")
        x_port = forwarded(self.x_port, "Port")
        host = x_host or headers.get("Host")
        if host and (x_host or x_port):
            if x_port:
                host = f"{re.sub(r':[0-9]*$', '', host)}:{x_port}"
            adapted["headers"] = [
                *(header for header in scope["headers"]
                  if header[0].lower() != b"host"),
                (b"host", host.encode("latin-1"))]

        if x_prefix := forwarded(self.x_prefix, "Prefix"):
            # The proxy removed it, but the path has to start with it.
            prefix = x_prefix.rstrip("/")
            adapted["root_path"] = prefix
            adapted["path"] = prefix + scope["path"]
            if scope.get("raw_path"):
                adapted["raw_path"] = (
                    prefix.encode("latin-1") + scope["raw_path"])

        return adapted
