import pytest
from webtest import TestApp
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering.embedded import (
    Embedded, add_to_url, as_id, embed)


def call(view):
    app = Application()
    app.resolver.router.register("/")(view)
    TestApp(app).get("/")


def test_embed():
    found = []

    def view(request):
        def note():
            found.append(request.get(Embedded, default=None))

        note()
        with embed(request, "/outer", "outer"):
            note()
            with pytest.raises(RuntimeError):
                with embed(request, "/inner", "inner"):
                    note()
                    raise RuntimeError("Broken.")
            # Even after an error.
            note()
        note()
        return Response(200)

    call(view)
    assert found == [
        None, ("/outer", "outer"), ("/inner", "outer__inner"),
        ("/outer", "outer"), None]


@pytest.mark.parametrize("name, expected", (
    ("bank", "bank"),
    ("my-bank2", "my-bank2"),
    ("compte été", "compte_20_e9t_e9"),
    # It can't be mistaken for two levels.
    ("a__b", "a_5f_5fb"),
))
def test_as_id(name, expected):
    assert as_id(name) == expected


@pytest.mark.parametrize("url, expected", (
    ("", "?page=a%26b"),
    ("?page=c&x=1&p%61ge=d&pages=2", "?x=1&pages=2&page=a%26b"),
    ("/tabs", "/tabs?page=a%26b"),
    ("?x=1", "?x=1&page=a%26b"),
))
def test_add_to_url(url, expected):
    assert add_to_url(url, "page", "a&b") == expected
