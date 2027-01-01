import pytest
from kettu.proxy import TrustedProxies
from wolfsgi.wsgi import Request
from wolfsgi.wsgi.proxy import ProxyMiddleware


ALL = TrustedProxies(x_host=1, x_port=1, x_prefix=1)


def adapt(trusted=ALL, **headers):
    environ = {
        "REMOTE_ADDR": "10.0.0.1",
        "wsgi.url_scheme": "http",
        "HTTP_HOST": "backend:8080",
        "SERVER_NAME": "backend",
        "SERVER_PORT": "8080",
        "SCRIPT_NAME": "",
    }
    server = dict(environ)
    environ.update({
        f"HTTP_X_FORWARDED_{name}": value for name, value in headers.items()})
    ProxyMiddleware(
        lambda environ, start_response: [], trusted)(environ, None)
    assert environ["proxymiddleware.canonical"] == server
    return environ


def test_proxy_without_headers():
    environ = adapt()
    assert environ["REMOTE_ADDR"] == "10.0.0.1"
    assert Request(environ).application_uri == "http://backend:8080"


@pytest.mark.parametrize("headers, uri, port", (
    ({"HOST": "example.com"}, "http://example.com", "80"),
    ({"HOST": "example.com", "PROTO": "https"}, "https://example.com", "443"),
    ({"HOST": "example.com:81"}, "http://example.com:81", "81"),
    ({"HOST": "example.com", "PORT": "82"}, "http://example.com:82", "82"),
    ({"PORT": "83"}, "http://backend:83", "83"),
    ({"HOST": "example.com", "PREFIX": "/app"}, "http://example.com/app",
     "80"),
    ({"HOST": "example.com", "PREFIX": "/app/"}, "http://example.com/app",
     "80"),
    ({"HOST": "example.com", "PREFIX": "/"}, "http://example.com", "80"),
))
def test_proxy_uri(headers, uri, port):
    environ = adapt(**headers)
    assert Request(environ).application_uri == uri
    assert environ["SERVER_PORT"] == port


def test_proxy_default():
    """The client could send the headers that the proxy doesn't set."""
    environ = adapt(
        TrustedProxies(), FOR="1.1.1.1", PROTO="https",
        HOST="evil.com", PORT="82", PREFIX="/evil")
    assert environ["REMOTE_ADDR"] == "1.1.1.1"
    assert Request(environ).application_uri == "https://backend:8080"


def test_proxy_trusts_the_last_value():
    assert adapt(FOR="1.1.1.1, 2.2.2.2")["REMOTE_ADDR"] == "2.2.2.2"


def test_proxy_trusted():
    values = {"FOR": "1.1.1.1, 2.2.2.2"}
    environ = adapt(TrustedProxies(x_for=2), **values)
    assert environ["REMOTE_ADDR"] == "1.1.1.1"
    environ = adapt(TrustedProxies(x_for=0), **values)
    assert environ["REMOTE_ADDR"] == "10.0.0.1"
