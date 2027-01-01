from kettu.headers import parse_host
from kettu.proxy import TrustedProxies
from wolfsgi.wsgi.headers import Headers
from wolfsgi.wsgi.nodes import Node
from wolfsgi.wsgi.types import WSGICallable, WSGIEnviron


# What the server gave, kept before it is replaced.
CANONICAL = (
    "REMOTE_ADDR",
    "wsgi.url_scheme",
    "HTTP_HOST",
    "SERVER_NAME",
    "SERVER_PORT",
    "SCRIPT_NAME",
)


class ProxyMiddleware(Node):
    """Restore what the client sent to the proxy, around any WSGI application.

    Only use it behind a proxy that sets the `X-Forwarded-*` headers. `trusted`
    tells how many proxies add a value to each of them.

    A malformed host is a 400: see `Node`.
    """

    def __init__(
            self, app, trusted: TrustedProxies = TrustedProxies()) -> None:
        self.app = app
        self.trusted = trusted

    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        environ["proxymiddleware.canonical"] = {
            name: environ.get(name) for name in CANONICAL}

        forwarded = self.trusted.read(Headers(environ))

        if forwarded.client:
            environ["REMOTE_ADDR"] = forwarded.client

        if forwarded.scheme:
            environ["wsgi.url_scheme"] = forwarded.scheme

        if forwarded.host:
            environ["HTTP_HOST"] = forwarded.host
            environ["SERVER_NAME"], port = parse_host(forwarded.host)
            if port is None:
                port = 443 if environ.get("wsgi.url_scheme") == "https" else 80
            # Always a string: see the PEP 3333.
            environ["SERVER_PORT"] = str(port)

        if forwarded.port:
            host = environ.get("HTTP_HOST")
            if host:
                host, _ = parse_host(host)
                environ["HTTP_HOST"] = f"{host}:{forwarded.port}"
            environ["SERVER_PORT"] = forwarded.port

        if forwarded.prefix is not None:
            environ["SCRIPT_NAME"] = forwarded.prefix

        return self.app
