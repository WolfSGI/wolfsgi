"""A page made of other views."""
import sys
from importlib import import_module
from pathlib import Path
import pytest
from webtest import TestApp


EXAMPLES = Path(__file__).parent.parent


@pytest.fixture
def create_client(monkeypatch):
    # `pytest`, unlike `python -m pytest`, does not add this folder.
    monkeypatch.syspath_prepend(EXAMPLES)
    app = import_module("wsgi.profile.app")
    yield lambda *pages, user="ana": TestApp(
        app.create_app(*pages), extra_environ={"REMOTE_USER": user})
    # The other tests import a copy of the examples.
    for name in [*sys.modules]:
        if name == "wsgi" or name.startswith("wsgi."):
            del sys.modules[name]


def titles(page):
    return [link.text for link in page.html.find("nav").ul("a")]


def test_menu(create_client):
    page = create_client("messaging", "password", "cousers").get("/")
    assert titles(page) == [
        "Your data", "Change the password", "Notifications", "Co-users"]
    assert "Welcome" in page
    assert titles(create_client("password").get("/")) == [
        "Your data", "Change the password"]


def test_not_owner(create_client):
    client = create_client("cousers", user="couser")
    assert titles(client.get("/")) == ["Your data"]
    client.get("/?page=cousers", status=404)


def test_disabled(create_client):
    client = create_client("messaging")
    client.get("/?page=password", status=404)
    client.post("/?page=password", status=404)


def test_password(create_client):
    client = create_client("password")
    page = client.get("/?page=password").form.submit("save")
    assert "Required" in page
    assert len(titles(page)) == 2
    page.form["password"] = "secret"
    page = page.form.submit("save", status=303)
    assert page.location == "?page=password"
    assert "Required" not in client.get(f"/{page.location}")


def test_all_the_pages(create_client):
    client = create_client("password", "messaging")
    page = client.get("/").click("All the pages")
    assert "Welcome" in page and len(page.html("form")) == 2
    assert len(page.click("One page").html("form")) == 0
