"""A form in several steps."""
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
    app = import_module("wsgi.wizard.app")
    yield TestApp(app.create_app(tmp_path))
    # The other tests import a copy of the examples.
    for name in [*sys.modules]:
        if name == "wsgi" or name.startswith("wsgi."):
            del sys.modules[name]


def submit(page, button="next", date=None, **values):
    for name, value in values.items():
        page.form[name] = value
    if date:
        # A date is a group of fields, made by deform.
        page.form["date"] = date
    return page.form.submit(button)


def test_report(client):
    page = submit(client.get("/"), name="Ana", date="1980-02-01").follow()
    assert "The guardian" not in page
    page = submit(page, "save", date="1970-01-01", description="A fall")
    # Back to the first step.
    assert "This is after the accident." in page
    assert page.form["name"].value == "Ana"
    page = submit(page, date="1960-02-01").follow()
    assert page.form["description"].value == "A fall"
    assert "Thank you, Ana." in submit(page, "save")
    assert client.get("/").form["name"].value == ""


def test_minor(client):
    page = submit(client.get("/"), name="Ana", date="2020-02-01").follow()
    assert "Who is responsible for this minor?" in page
    # The guardian is still missing.
    page = submit(
        client.get("/?step=accident"), "save",
        date="2026-01-01", description="A fall")
    assert page.location.endswith("?step=guardian")
