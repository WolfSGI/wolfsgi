import typing as t
from kettu.headers import parse_host
from wolfsgi.core.proxy import BaseProxyMiddleware
from wolfsgi.wsgi.types import WSGIEnviron, StartResponse


# What the server gave, kept before it is replaced.
CANONICAL = (
    "REMOTE_ADDR",
    "wsgi.url_scheme",
    "HTTP_HOST",
    "SERVER_NAME",
    "SERVER_PORT",
    "SCRIPT_NAME",
)


class ProxyMiddleware(BaseProxyMiddleware):

    def __call__(
        self, environ: WSGIEnviron, start_response: StartResponse
    ) -> t.Iterable[bytes]:

        environ["proxymiddleware.canonical"] = {
            name: environ.get(name) for name in CANONICAL}

        x_for = self.get_value(self.x_for, environ.get("HTTP_X_FORWARDED_FOR"))
        if x_for:
            environ["REMOTE_ADDR"] = x_for

        x_proto = self.get_value(
            self.x_proto, environ.get("HTTP_X_FORWARDED_PROTO")
        )
        if x_proto:
            environ["wsgi.url_scheme"] = x_proto

        x_host = self.get_value(
            self.x_host, environ.get("HTTP_X_FORWARDED_HOST"))
        if x_host:
            environ["HTTP_HOST"] = x_host
            environ["SERVER_NAME"], port = parse_host(x_host)
            if port is None:
                port = 443 if environ.get("wsgi.url_scheme") == "https" else 80
            # Always a string: see the PEP 3333.
            environ["SERVER_PORT"] = str(port)

        x_port = self.get_value(
            self.x_port, environ.get("HTTP_X_FORWARDED_PORT"))
        if x_port:
            host = environ.get("HTTP_HOST")
            if host:
                host, _ = parse_host(host)
                environ["HTTP_HOST"] = f"{host}:{x_port}"
            environ["SERVER_PORT"] = x_port

        x_prefix = self.get_value(
            self.x_prefix, environ.get("HTTP_X_FORWARDED_PREFIX")
        )
        if x_prefix:
            environ["SCRIPT_NAME"] = x_prefix

        return self.app(environ, start_response)
