"""Views that only live in a slot, and answer there."""
import sys
from importlib import import_module
from pathlib import Path
import pytest
from webtest import TestApp


EXAMPLES = Path(__file__).parent.parent


@pytest.fixture
def client(tmp_path, monkeypatch):
    # `pytest`, unlike `python -m pytest`, does not add this folder.
    monkeypatch.syspath_prepend(EXAMPLES)
    app = import_module("wsgi.slot_views.app")
    yield TestApp(app.create_app(tmp_path))
    # The other tests import a copy of the examples.
    for name in [*sys.modules]:
        if name == "wsgi" or name.startswith("wsgi."):
            del sys.modules[name]


@pytest.mark.parametrize("path, slots", (
    ("/", "/@@slot:"),
    ("/articles/zorro?q=1", "/articles/zorro/@@slot:"),
    ("/articles/%C3%A9t%C3%A9", "/articles/%C3%A9t%C3%A9/@@slot:"),
))
def test_form_in_a_slot(client, path, slots):
    page = client.get(path)
    title = page.html.h1.text
    form = page.forms["form-newsletter"]
    assert f"{slots}newsletter" in form.action

    # Its errors are in the same page.
    form["mail"] = "ana"
    page = form.submit("subscribe", status=200)
    assert "Invalid email address" in page
    assert page.html.h1.text == title

    # The HTTP session is saved, even if the page was not finished.
    form = page.forms["form-newsletter"]
    form["mail"] = "ana@example.com"
    answer = form.submit("subscribe", status=303)
    assert answer.location == f"http://localhost{path}"
    assert "The next one is for ana@example.com." in answer.follow()

    # Nothing can be sent anymore: the page doesn't have the form.
    form.submit("subscribe", status=404)


def test_item(client):
    page = client.get("/articles/zorro")
    page = page.forms["tools__vote"].submit(status=303).follow()
    assert page.request.path == "/articles/zorro"
    assert "I like it (1)" in page


def test_unknown(client):
    client.post("/@@slot:unknown", status=404)
    client.post("/unknown/@@slot:newsletter", status=404)
    # The page only accepts a GET.
    client.post("/", status=405)
    client.put("/@@slot:newsletter", status=404)
    assert "The news" in client.get("/@@slot:newsletter")


def test_command(examples):
    client = TestApp(examples("slot_views", "wsgi/slot_views"))
    assert "The news" in client.get("/")
