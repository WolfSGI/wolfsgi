import re
import colander
import pytest
from collections import Counter
from html import escape
from webtest import TestApp
from wolfsgi.form import Form, trigger
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering.composed import ComposedPage
from wolfsgi.wsgi.rendering.ui import UI


class Tabs(ComposedPage):

    def render(self, request, sections, *, context=None):
        links = "".join(
            f'<a href="{escape(section.url)}">{escape(section.title)}</a>'
            for section in sections)
        return f"<nav>{links}</nav>" + "".join(
            section.content for section in sections
            if section.content is not None)


def create_form(field):

    class FieldForm(Form):

        def get_schema(self, request, *, context=None):
            schema = colander.Schema()
            schema.add(colander.SchemaNode(colander.String(), name=field))
            return schema

        @trigger(name="save", title="Save")
        def save(self, request, data, *, context=None):
            values = self.get_form(request, context=context).validate(data)
            return Response.redirect(f"/saved/{values[field]}")

    return FieldForm


def create_client(composed):
    app = Application()
    ui = UI()
    app.use(ui)

    @ui.layouts.register(..., name="")
    def layout(request, *, view, context, name, content):
        return f"<html><body>{content}</body></html>"

    app.resolver.router.register("/")(composed)
    return TestApp(app)


@pytest.fixture(params=(False, True))
def client(request):
    composed = Tabs(show_all=request.param)
    inner = Tabs(selector="sub", show_all=request.param)

    # The same field twice.
    inner.register(..., name="city")(create_form("city"))
    composed.register(..., name="city")(create_form("city"))
    composed.register(..., name="iban")(create_form("iban"))
    composed.register(..., name="inner")(inner)

    return create_client(composed)


def get_form(page, action):
    return next(
        form for form in page.forms.values() if form.action == action)


@pytest.mark.parametrize("url, field", (
    ("?page=city", "city"),
    ("?page=iban", "iban"),
    ("?page=inner&sub=city", "city"),
))
def test_forms(client, url, field):
    page = get_form(client.get(f"/{url}"), url).submit("save")
    # Only the submitted one has errors.
    assert page.text.count("Required") == 1
    assert "Required" in page.html.find("form", action=url).text
    assert page.text.count("<body>") == 1

    form = get_form(page, url)
    form[field] = "typed"
    answer = form.submit("save", status=303)
    assert answer.location.endswith("/saved/typed")


def test_ids_are_unique(client):
    page = client.get("/?page=inner")
    ids = Counter(re.findall(r'\bid="([^"]+)"', page.text))
    assert ids and set(ids.values()) == {1}


def test_forms_keep_the_toggle():
    composed = Tabs(toggle="all")
    for name in ("city", "iban"):
        composed.register(..., name=name)(create_form(name))
    url = "?page=iban&all=1"
    page = get_form(create_client(composed).get("/?all=1"), url).submit("save")
    assert page.text.count("Required") == 1
    # The other one is a link, that displays both again.
    assert len(page.html("form")) == 1 and get_form(page, url)
    assert page.html.find("a", href="?page=city&all=1")


def test_the_same_form_in_several_pages():
    form = create_form("city")()
    pages = []
    for name in ("x", "y"):
        pages.append(Tabs())
        pages[-1].register(..., name=name)(form)
    for page, action in zip(pages, ("?page=x", "?page=y")):
        answer = create_client(page).get("/").forms[0].submit("save")
        assert "Required" in answer
        assert answer.forms[0].action == action


def test_unknown_button(client):
    client.post("/?page=city", {"city": "typed"}, status=400)
