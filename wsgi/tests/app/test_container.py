"""What an application answers when its services fail, or with a stream.

The container itself is tested in wolfsgi.core.
"""
import pytest
import svcs
from contextlib import contextmanager
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError
from wolfsgi.wsgi import Application, Response


class First:
    pass


@pytest.fixture
def closed():
    """The services that are closed, in order."""
    return []


@pytest.fixture
def registry():
    return svcs.Registry()


@pytest.fixture
def register(registry, closed):

    def register(service, *, fails_with=None):

        @contextmanager
        def factory():
            yield service()
            closed.append(service)
            if fails_with is not None:
                raise fails_with

        registry.register_factory(service, factory)

    return register


def call(registry, view):
    app = Application(resolver=Mock(resolve=view), services=registry)
    errors = []

    def on_error(sender, exc_info):
        errors.append(exc_info[1])

    app.events.lifecycle.on_error.connect(on_error)
    start_response = Mock()
    body = b"".join(app(EnvironBuilder.blank("/").environ, start_response))
    start_response.assert_called_once()
    return start_response.call_args.args[0], body, errors


def test_response(registry, register):
    error = ValueError("a secret")
    register(First, fails_with=error)

    def view(request):
        request.get(First)
        return Response(200, "Saved.")

    status, body, errors = call(registry, view)
    assert status == "500 Internal Server Error"
    assert b"Saved." not in body
    assert b"a secret" not in body
    assert errors == [error]


def test_streamed_response(registry, register, closed):
    """The services are closed before the first block is sent."""
    def blocks():
        assert closed
        yield b"Some "
        yield b"blocks."

    def view(request):
        request.get(First)
        return Response(200, blocks())

    register(First)
    assert call(registry, view) == ("200 OK", b"Some blocks.", [])


def test_streamed_response_error(registry, register):
    sent = []

    def blocks():
        sent.append(True)
        yield b"Some blocks."

    def view(request):
        request.get(First)
        return Response(200, blocks())

    register(First, fails_with=ValueError())
    status, body, errors = call(registry, view)
    assert status == "500 Internal Server Error"
    assert not sent


def test_http_error_is_still_the_answer(registry, register):
    def view(request):
        request.get(First)
        raise HTTPError(404, "Not here.")

    register(First, fails_with=ValueError())
    assert call(registry, view) == ("404 Not Found", b"Not here.", [])


@pytest.mark.parametrize("read", (1, 3))
def test_stream_with_its_own_services(registry, register, closed, read):
    """The first ones are closed before it starts, the others with it."""
    seen = []

    def view(request):
        services = request.services.registry
        seen.append(request.get(First))

        def blocks():
            assert len(closed) == 1
            with pytest.raises(RuntimeError):
                request.get(First)
            with request.bind(services):
                seen.append(request.get(First))
                yield b"Some "
                yield b"blocks."

        return Response(200, blocks())

    register(First)
    app = Application(resolver=Mock(resolve=view), services=registry)
    result = app(EnvironBuilder.blank("/").environ, Mock())
    received = [block for block, _ in zip(result, range(read))]
    # The server does it, even if the client left.
    result.close()

    assert received == [b"Some ", b"blocks."][:read]
    assert seen[0] is not seen[1]
    assert closed == [First, First]
