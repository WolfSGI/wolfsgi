"""A form displayed in a page that is not its own, like a slot."""
import re
import colander
import pytest
from chameleon_rs.zpt.template import PageTemplate
from collections import Counter
from webtest import TestApp
from wolfsgi.composed import ComposedPage
from wolfsgi.form import Form, trigger
from wolfsgi.form.wizard import Step, Wizard
from wolfsgi.wsgi import Application, Response
from wolfsgi.wsgi.rendering import renderer, responds
from wolfsgi.wsgi.rendering.embedded import embed
from wolfsgi.wsgi.rendering.templates import EXPRESSION_TYPES
from wolfsgi.wsgi.rendering.ui import UI


LAYOUT = PageTemplate(
    "<html><body>${structure: content}"
    "<aside>${structure: slot:aside}</aside></body></html>",
    expression_types={**PageTemplate.expression_types, **EXPRESSION_TYPES})


def create_schema(field):
    schema = colander.Schema()
    schema.add(colander.SchemaNode(colander.String(), name=field))
    return schema


def create_form(field):

    class FieldForm(Form):

        def get_schema(self, request, *, context=None):
            return create_schema(field)

        @trigger(name="save", title="Save")
        def save(self, request, data, *, context=None):
            values = self.get_form(request, context=context).validate(data)
            return Response.redirect(f"/saved/{values[field]}")

    return FieldForm()


class Tabs(ComposedPage):

    def render(self, request, sections, *, context=None):
        return "".join(section.content or "" for section in sections)


def create_tabs(*names, **options):
    tabs = Tabs(show_all=True, **options)
    for name in names:
        tabs.register(..., name=name)(create_form(name))
    return tabs


def create_client(page, aside, url):
    """A page, and a view that has its own route and is in a slot too."""
    app = Application()
    ui = UI()
    app.use(ui)

    @ui.layouts.register(..., name="")
    @renderer(template=LAYOUT, layout_name=None)
    def layout(request, *, view, context, name, content):
        return {"content": content}

    @ui.slots.register(..., name="aside")
    def show_aside(request, *, view, context, items):
        if view is aside:
            return ""
        with embed(request, url, "aside"):
            return responds.raw(aside.GET, request, layout_name=None)

    app.resolver.router.register("/")(page)
    app.resolver.router.register(url)(aside)
    return TestApp(app)


def get_actions(page):
    ids = Counter(re.findall(r'\bid="([^"]+)"', page.text))
    assert ids and set(ids.values()) == {1}
    return [form.get("action", "") for form in page.html("form")]


@pytest.mark.parametrize("page, actions", (
    (create_form("city"), [""]),
    (create_tabs("a", "b"), ["?page=a", "?page=b"]),
))
def test_form_in_a_slot(page, actions):
    client = create_client(page, create_form("mail"), "/newsletter")
    page = client.get("/")
    assert get_actions(page) == [*actions, "/newsletter"]

    form = page.forms["form-aside"]
    form["mail"] = "me"
    assert form.submit("save", status=303).location.endswith("/saved/me")

    # The errors are on the page of the form, that has it only once.
    form["mail"] = ""
    answer = form.submit("save")
    assert answer.request.path == "/newsletter"
    assert "Required" in answer and get_actions(answer) == [""]


def test_composed_page_in_a_slot():
    client = create_client(
        create_form("city"), create_tabs("x", "y"), "/tabs")
    page = client.get("/")
    assert get_actions(page) == ["", "/tabs?page=x", "/tabs?page=y"]
    assert 'id="deformField1-aside__x"' in page


def test_wizard_in_a_slot():

    class TwoSteps(Wizard):
        steps = tuple(
            Step(name, create_schema(name)) for name in ("one", "two"))

        def get_data(self, request, *, context=None):
            return {}

        def render(self, request, sections, *, context=None):
            return "".join(section.content or "" for section in sections)

        def conclude(self, request, values, *, context=None):
            return Response.redirect("/")

    client = create_client(create_form("city"), TwoSteps(), "/steps")
    assert get_actions(client.get("/")) == ["", "/steps?step=one"]


def test_ids_of_any_name():
    name = "compte été"
    client = create_client(
        create_tabs(name), create_form("mail"), "/newsletter")
    page = client.get("/")
    assert get_actions(page) == [
        "?page=compte%20%C3%A9t%C3%A9", "/newsletter"]
    assert 'id="deformField1-compte_20_e9t_e9"' in page
