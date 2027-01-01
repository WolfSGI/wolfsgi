import pytest
import webtest
from unittest.mock import Mock
from http import HTTPStatus
from kettu.response import ResponseHeaders
from wolfsgi.wsgi import Response


def test_can_set_status_from_numeric_value():
    response = Response(202)
    assert response.status == HTTPStatus.ACCEPTED


def test_raises_if_code_is_unknown():
    with pytest.raises(ValueError):
        Response(999)


def test_wrong_body_type():
    environ = {
        'PATH_INFO': '/'
    }
    response = Response(200, body=object())
    start_response = Mock()
    with pytest.raises(TypeError):
        list(response(environ, start_response))

    # The server can still answer something else.
    start_response.assert_not_called()


def test_bytes_representation_bodyless():
    app = webtest.TestApp(
        Response(HTTPStatus.ACCEPTED, headers={"Content-Type": "text/plain"})
    )
    response = app.get('/')
    assert response.status_int == 202
    assert response.body == b''
    assert list(response.headers.items()) == [
        ('content-type', 'text/plain'), ('content-length', '0')]


def test_representation_with_body():
    app = webtest.TestApp(
        Response(
            HTTPStatus.OK,
            body="Super",
            headers={"Content-Type": "text/plain"}
        )
    )
    response = app.get('/')
    assert response.status_int == 200
    assert response.body == b'Super'
    assert list(response.headers.items()) == [
        ('content-type', 'text/plain'), ('content-length', '5')]


def test_representation_bodyless_with_body():
    app = webtest.TestApp(
        Response(
            HTTPStatus.NO_CONTENT, body="Super")
    )
    response = app.get('/')
    assert response.status_int == 204
    assert response.body == b''
    assert list(response.headers.items()) == []


def test_304_no_content_type():
    app = webtest.TestApp(
        Response(HTTPStatus.NOT_MODIFIED)
    )
    response = app.get('/')
    assert response.status_int == 304
    assert response.body == b''
    assert list(response.headers.items()) == []


def test_1XX_no_content_type():
    app = webtest.TestApp(
        Response(HTTPStatus.CONTINUE)
    )
    response = app.get('/', status=100)
    assert response.status_int == 100
    assert response.body == b''
    assert list(response.headers.items()) == []


def test_response_cookies():
    response = Response()
    assert response.cookies == {}
    assert response.cookies is response.headers.cookies


@pytest.mark.parametrize("create", (
    lambda headers: Response(200, "body", headers),
    lambda headers: Response.json({}, headers=headers),
    lambda headers: Response.html("body", headers=headers),
    lambda headers: Response.redirect("/", headers=headers),
))
def test_headers_are_not_shared(create):
    shared = ResponseHeaders({"X-Name": "value"})
    shared.cookies["known"] = "known=1"
    response = create(shared)
    response.headers["X-Other"] = "other"
    response.cookies["new"] = "new=1"
    assert response.headers["X-Name"] == "value"
    assert set(response.cookies) == {"known", "new"}
    assert dict(shared) == {
        "x-name": "value", "set-cookie": ("known=1",)}


def test_headers_received_several_times():
    response = Response(headers=[("Vary", "Accept"), ("Vary", "Cookie")])
    assert response.headers["Vary"] == "Accept, Cookie"


@pytest.mark.parametrize("read", (1, 2))
def test_stream_is_closed_with_the_response(read):
    calls = []

    def stream():
        try:
            yield b"a"
            yield b"b"
        finally:
            calls.append("stream")

    response = Response(200, body=stream())
    result = response({}, Mock())
    blocks = iter(result)
    for _ in range(read):
        next(blocks)
    assert calls == []

    # The server does it, even if the client left.
    result.close()
    assert calls == ["stream"]


class Stream:
    """A body that is closed, but never read."""
    closed = 0

    def __iter__(self):
        return self

    def __next__(self):
        raise AssertionError

    def close(self):
        self.closed += 1


@pytest.mark.parametrize("method, status", (("HEAD", 200), ("GET", 204)))
def test_stream_that_is_not_sent(method, status):
    """Nothing is left to close for the server."""
    body = Stream()
    result = Response(status, body)({"REQUEST_METHOD": method}, Mock())
    assert b"".join(result) == b""
    assert body.closed == 1


def test_whole_content_is_a_list():
    """Some servers, like granian, send it faster."""
    assert Response(200, "text")({}, Mock()) == [b"text"]
